"""Refresh daily supplier charges attributable to the project's model keys."""

import base64
import datetime as dt
import hashlib
import json
import os
import re
import time
import uuid
from collections import defaultdict
from decimal import Decimal
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from cryptography.fernet import Fernet

from . import providers
from .store import audit, db, now, secret


class BillingSetup(Exception):
    pass


class BillingError(Exception):
    pass


def initialize(c):
    c.executescript("""
        CREATE TABLE IF NOT EXISTS synced_model_bill(
            platform TEXT, key_ref TEXT, day TEXT, model TEXT, currency TEXT, amount INTEGER NOT NULL,
            updated TEXT NOT NULL, PRIMARY KEY(platform,key_ref,day,model,currency));
        CREATE INDEX IF NOT EXISTS synced_bill_period ON synced_model_bill(day,platform,model,currency);
        CREATE TABLE IF NOT EXISTS provider_bill_sync(
            platform TEXT PRIMARY KEY, attempt TEXT, success TEXT, state TEXT, message TEXT, token TEXT);
        CREATE TABLE IF NOT EXISTS bailian_billing_connection(id INTEGER PRIMARY KEY, credentials BLOB NOT NULL);
        CREATE VIEW IF NOT EXISTS model_bill_ledger AS
        SELECT day,platform,model,kind,currency,amount,source,updated,'manual' origin
        FROM provider_bill m WHERE NOT EXISTS (
            SELECT 1 FROM synced_model_bill s WHERE s.day=m.day AND s.platform=m.platform
            AND s.model=m.model AND s.currency=m.currency)
        UNION ALL
        SELECT s.day,s.platform,s.model,
            COALESCE((SELECT MIN(kind) FROM model_call m WHERE m.platform=s.platform AND m.model=s.model
                      HAVING COUNT(DISTINCT kind)=1),'model_total'),
            s.currency,SUM(s.amount),'供应商账单 API',MAX(s.updated),'api'
        FROM synced_model_bill s GROUP BY s.day,s.platform,s.model,s.currency;
        CREATE INDEX IF NOT EXISTS model_call_platform_model_kind ON model_call(platform,model,kind);
    """)


def atlas_keys():
    with db() as c:
        row = c.execute("SELECT * FROM model_provider WHERE id='atlas'").fetchone()
    keys = set()
    for kind in providers.KINDS:
        cfg = providers.capability(dict(row), kind) if row else None
        if (
            cfg
            and urlsplit(cfg["url"]).hostname == "api.atlascloud.ai"
            and cfg.get("key")
        ):
            keys.add(cfg["key"])
    if not keys:
        raise BillingSetup("请在模型平台中保存 Atlas Cloud 的模型连接。")
    return keys


def matches_key(redacted, key):
    # Atlas returns the first and last characters of the credential beside its public ID.
    parts = re.split(r"\*+|\.{3,}|…+", redacted or "")
    return (
        len(parts) == 2
        and len(parts[0].removeprefix("apikey-")) >= 4
        and len(parts[1]) >= 4
        and key.startswith(parts[0])
        and key.endswith(parts[1])
    )


def atlas_page(key, params):
    req = Request(
        "https://api.atlascloud.ai/public/v1/model-costs?"
        + urlencode(params, doseq=True),
        headers={"User-Agent": "TruPic/1.0", "Accept": "application/json"},
    )
    req.add_unredirected_header("Authorization", "Bearer " + key)
    with urlopen(req, timeout=20) as r:
        return json.load(r, parse_float=Decimal)


def add_charge(totals, day, model, currency, amount):
    if (
        not isinstance(model, str)
        or not model.strip()
        or not re.fullmatch("[A-Za-z]{3}", currency or "")
    ):
        raise BillingError("账单明细缺少模型名称或币种。")
    value = Decimal(str(amount))
    if not value.is_finite():
        raise BillingError("账单金额无效。")
    totals[day, model.strip(), currency.upper()] += value


def atlas_charges(start, end):
    snapshots = {}
    claimed = set()
    for key in atlas_keys():
        totals = defaultdict(Decimal)
        params = {
            "start_date": str(start),
            "end_date": str(end),
            "timezone": "UTC",
            "scope": "self",
            "limit": 1000,
        }
        params["group_by[]"] = ["model", "api_key"]
        seen, matched_ids = set(), set()
        while True:
            page = atlas_page(key, params)
            if page.get("scope") != "self" or not isinstance(
                page.get("has_more"), bool
            ):
                raise BillingError("Atlas 账单返回的范围或分页信息异常。")
            for bucket in page["data"]:
                day = bucket["date"]
                if not str(start) <= day < str(end):
                    raise BillingError("Atlas 返回了所选账期外的明细。")
                for item in bucket["results"]:
                    owner = item.get("api_key") or {}
                    if not owner.get("id") or not owner.get("redacted"):
                        # No key means the charge cannot be attributed to this project.
                        if owner.get("id"):
                            raise BillingError(
                                "Atlas 未返回密钥掩码，无法确认费用归属。"
                            )
                        continue
                    if matches_key(owner["redacted"], key):
                        matched_ids.add(owner["id"])
                        amount = item["amount"]
                        add_charge(
                            totals,
                            day,
                            item["model"]["name"],
                            amount["currency"],
                            amount["value"],
                        )
            if not page["has_more"]:
                break
            cursor = page.get("next_page")
            if not cursor or cursor in seen:
                raise BillingError("Atlas 账单分页不完整。")
            seen.add(cursor)
            params["page"] = cursor
        if len(matched_ids) > 1 or matched_ids & claimed:
            raise BillingError("存在无法区分的账单密钥，已保留上次结果。")
        claimed.update(matched_ids)
        snapshots[hashlib.sha256(key.encode()).hexdigest()] = totals
    return snapshots


def billing_cipher():
    return Fernet(
        base64.urlsafe_b64encode(
            hashlib.sha256(secret("billing.key").encode()).digest()
        )
    )


def save_bailian_connection(c, data, actor):
    fields = [data.get(k) for k in ("access", "secret", "keyIds")]
    if any(not isinstance(v, str) or not v.strip() or len(v) > 2000 for v in fields):
        raise ValueError("请填写账单 AccessKey ID、Secret 和项目的百炼 API Key ID。")
    access, credential, ids = (v.strip() for v in fields)
    key_ids = [k.strip() for k in ids.split(",") if k.strip()]
    if not key_ids or any(
        k.startswith("sk-") or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", k)
        for k in key_ids
    ):
        raise ValueError("请填写百炼控制台中的 API Key ID，多个 ID 用英文逗号分隔。")
    encrypted = billing_cipher().encrypt(
        json.dumps([access, credential, key_ids]).encode()
    )
    c.execute(
        "INSERT OR REPLACE INTO bailian_billing_connection VALUES(1,?)", (encrypted,)
    )
    # Cancel any old lease so a response for the previous configuration cannot overwrite this one.
    c.execute("""UPDATE provider_bill_sync SET attempt='1970-01-01',state='pending',token=NULL,message=NULL
                 WHERE platform='bailian'""")
    audit(c, actor, "更新百炼账单连接", "")


def bailian_credentials():
    with db() as c:
        saved = c.execute(
            "SELECT credentials FROM bailian_billing_connection WHERE id=1"
        ).fetchone()
    if saved:
        return json.loads(billing_cipher().decrypt(saved[0]))
    return (
        os.getenv("TRUPIC_BAILIAN_BILLING_ACCESS_KEY_ID"),
        os.getenv("TRUPIC_BAILIAN_BILLING_ACCESS_KEY_SECRET"),
        [
            k.strip()
            for k in os.getenv("TRUPIC_BAILIAN_BILLING_KEY_IDS", "").split(",")
            if k.strip()
        ],
    )


def bailian_charges(start, end):
    access, credential, key_ids = bailian_credentials()
    if not (access and credential and key_ids):
        raise BillingSetup("待配置阿里云只读账单 AccessKey 和本项目的百炼 API Key ID。")
    from aliyunsdkcore.client import AcsClient
    from aliyunsdkcore.request import CommonRequest

    client = AcsClient(
        access,
        credential,
        "cn-hangzhou",
        auto_retry=False,
        connect_timeout=5,
        timeout=20,
    )
    snapshots = {key: defaultdict(Decimal) for key in key_ids}
    day = start
    while day < end:
        seen = set()
        req = CommonRequest(
            domain="business.aliyuncs.com",
            version="2017-12-14",
            action_name="DescribeInstanceBill",
        )
        req.set_protocol_type("https")
        req.set_accept_format("json")
        for k, v in {
            "BillingCycle": str(day)[:7],
            "BillingDate": str(day),
            "Granularity": "DAILY",
            "MaxResults": 300,
            "IsBillingItem": "true",
            "IsHideZeroCharge": "false",
        }.items():
            req.add_query_param(k, v)
        while True:
            page = json.loads(client.do_action_with_exception(req), parse_float=Decimal)
            if page.get("Success") is not True:
                raise BillingError("百炼账单查询未成功，请检查 RAM 账单读取权限。")
            data = page["Data"]
            items = data["Items"]
            for item in items["Item"] if isinstance(items, dict) else items:
                # Official inference instance ID: ApiKeyID;workspace;model;meter;channel;flag.
                fields = item["InstanceID"].split(";")
                if len(fields) < 4 or fields[0] not in key_ids:
                    continue
                if item["BillingDate"] != str(day):
                    raise BillingError("百炼返回了所选账期外的明细。")
                add_charge(
                    snapshots[fields[0]],
                    str(day),
                    fields[2],
                    item["Currency"],
                    item["PretaxAmount"],
                )
            cursor = data.get("NextToken")
            if not cursor:
                break
            if cursor in seen:
                raise BillingError("百炼账单分页不完整。")
            seen.add(cursor)
            req.add_query_param("NextToken", cursor)
        day += dt.timedelta(days=1)
    return snapshots


def sync_provider(platform):
    attempt, token = now(), uuid.uuid4().hex
    with db(True) as c:
        # A second worker may take over after an interrupted fetch. Only the current lease can publish.
        claimed = c.execute(
            """INSERT INTO provider_bill_sync(platform,attempt,state,token)
            VALUES(?,?,'running',?) ON CONFLICT(platform) DO UPDATE SET
            attempt=excluded.attempt,state='running',message=NULL,token=excluded.token
            WHERE (julianday(excluded.attempt)-julianday(provider_bill_sync.attempt))*1440 >=
              CASE state WHEN 'setup' THEN 1 WHEN 'error' THEN 10 ELSE 60 END""",
            (platform, attempt, token),
        ).rowcount
    if not claimed:
        return
    end = dt.date.fromisoformat(attempt[:10]) + dt.timedelta(days=1)
    start = end - dt.timedelta(days=35)
    state, message = "ok", ""
    try:
        fetch = atlas_charges if platform == "atlas" else bailian_charges
        snapshots = fetch(start, end)
        with db(True) as c:
            if not c.execute(
                "SELECT 1 FROM provider_bill_sync WHERE platform=? AND token=?",
                (platform, token),
            ).fetchone():
                return
            stamp = now()
            for ref, totals in snapshots.items():
                c.execute(
                    "DELETE FROM synced_model_bill WHERE platform=? AND key_ref=? AND day>=? AND day<?",
                    (platform, ref, str(start), str(end)),
                )
                c.executemany(
                    "INSERT INTO synced_model_bill VALUES(?,?,?,?,?,?,?)",
                    (
                        (
                            platform,
                            ref,
                            day,
                            model,
                            currency,
                            round(amount * 1_000_000),
                            stamp,
                        )
                        for (day, model, currency), amount in totals.items()
                    ),
                )
            c.execute(
                "UPDATE provider_bill_sync SET success=?,state='ok',message=NULL WHERE platform=?",
                (stamp, platform),
            )
        return
    except BillingSetup as e:
        state, message = "setup", str(e)
    except BillingError as e:
        state, message = "error", str(e)
    except HTTPError as e:
        state, message = (
            "error",
            f"供应商账单接口返回 HTTP {e.code}，请检查账单权限或稍后重试。",
        )
    except Exception as e:  # noqa: BLE001 — record provider failures without leaking signed requests
        # SDK exceptions may include signed request URLs and account identifiers.
        state, message = (
            "error",
            f"读取账单失败（{type(e).__name__}），已保留上次结果。",
        )
    with db(True) as c:
        c.execute(
            "UPDATE provider_bill_sync SET state=?,message=? WHERE platform=? AND token=?",
            (state, message, platform, token),
        )


def run_worker():
    import logging

    while True:
        for platform in ("atlas", "bailian"):
            try:
                sync_provider(platform)
            except Exception:
                logging.getLogger(__name__).exception(
                    "Billing worker could not update sync state for %s", platform
                )
        time.sleep(60)
