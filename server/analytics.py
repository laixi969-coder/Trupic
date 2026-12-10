"""Read-only operating reports over the workspace, growth, production and billing ledgers."""

import datetime as dt

from flask import abort, jsonify, request

from . import agent_store, costs, merchant_blind, providers
from .store import audit, db, now, surface

PAGES = {
    "overview",
    "merchants",
    "growth",
    "delivery",
    "models",
    "finance",
    "operations",
}
CHANNELS = ("merchant", "agent", "both", "unattributed")
VALUE_SIGNALS = (
    "'copy','download','convert','playbook_confirm','screenshot_reply','knowledge_card'"
)

# A retained merchant may obtain value from advice without ever commissioning a work.
ACTIVITY = f"""
    SELECT tenant, created FROM job
    UNION ALL SELECT tenant, created FROM merchant_signal WHERE signal_type IN ({VALUE_SIGNALS})
    UNION ALL SELECT tenant, created FROM offline_material
"""
DELIVERED_WORKS = """SELECT tenant,created FROM work UNION ALL
    SELECT tenant,created FROM offline_material WHERE status='delivered'"""
REFUNDS = """SELECT target id, MIN(created) refunded FROM audit
    WHERE actor='payment-bridge' AND action='原单全额退款并冲回权益' GROUP BY target"""
CASH = f"""
    SELECT id,tenant,paid stamp,cents amount FROM purchase WHERE paid IS NOT NULL
    UNION ALL SELECT p.id,p.tenant,r.refunded,-p.cents FROM purchase p JOIN ({REFUNDS}) r ON r.id=p.id
"""


def initialize(c):
    c.executescript("""
        CREATE TABLE IF NOT EXISTS analytics_start(id INTEGER PRIMARY KEY, stamp TEXT NOT NULL);
        INSERT OR IGNORE INTO analytics_start VALUES(1,strftime('%Y-%m-%dT%H:%M:%SZ','now'));
        CREATE TABLE IF NOT EXISTS analytics_acquisition(
            guest TEXT NOT NULL,kind TEXT NOT NULL,owner TEXT NOT NULL,created TEXT NOT NULL,
            PRIMARY KEY(guest,kind));
        INSERT OR IGNORE INTO analytics_acquisition SELECT guest,kind,owner,created FROM attribution;
        CREATE TRIGGER IF NOT EXISTS analytics_first_source AFTER INSERT ON attribution
        BEGIN INSERT OR IGNORE INTO analytics_acquisition VALUES(NEW.guest,NEW.kind,NEW.owner,NEW.created); END;
        CREATE TABLE IF NOT EXISTS analytics_quote(tenant TEXT,day TEXT,flow TEXT,surface TEXT,
            PRIMARY KEY(tenant,day,flow,surface));
        CREATE TABLE IF NOT EXISTS merchant_followup(
            tenant TEXT NOT NULL,segment TEXT NOT NULL,note TEXT NOT NULL,next_day TEXT NOT NULL,
            updated TEXT NOT NULL,revision INTEGER NOT NULL,PRIMARY KEY(tenant,segment));
        CREATE TABLE IF NOT EXISTS promotion_touch(
            day TEXT NOT NULL, tenant TEXT NOT NULL, event TEXT NOT NULL, surface TEXT NOT NULL,
            code TEXT NOT NULL, channel TEXT NOT NULL, owner TEXT NOT NULL, kind TEXT NOT NULL,
            PRIMARY KEY(day,tenant,event,surface,code,channel));
        CREATE INDEX IF NOT EXISTS analytics_job_date ON job(created,tenant);
        CREATE INDEX IF NOT EXISTS analytics_work_tenant ON work(tenant,created);
        CREATE INDEX IF NOT EXISTS analytics_purchase_paid ON purchase(tenant,paid);
        CREATE INDEX IF NOT EXISTS analytics_attribution_guest ON attribution(guest,created);
        CREATE INDEX IF NOT EXISTS analytics_signal_date ON merchant_signal(created,tenant);
        CREATE INDEX IF NOT EXISTS analytics_audit_action ON audit(action,target,created);
        CREATE TRIGGER IF NOT EXISTS analytics_job_attempt AFTER UPDATE OF state ON job
        WHEN NEW.state='running' AND OLD.state!='running'
        BEGIN UPDATE job SET run_count=run_count+1 WHERE id=NEW.id; END;
        CREATE TRIGGER IF NOT EXISTS analytics_model_call AFTER INSERT ON model_call
        BEGIN
            UPDATE model_call SET retried=COALESCE((SELECT run_count>1 FROM job WHERE id=NEW.job),0),
            backup_used=EXISTS(SELECT 1 FROM model_backup b JOIN model_route r ON r.kind=b.kind
                WHERE b.kind=NEW.kind AND b.platform=NEW.platform AND r.platform!=b.platform)
            WHERE id=NEW.id;
        END;
    """)


def rows(c, sql, args=()):
    return [dict(row) for row in c.execute(sql, args)]


def one(c, sql, args=()):
    return dict(c.execute(sql, args).fetchone())


def scope(c, args):
    channel = args.get("channel", "")
    industry = args.get("industry", "")
    if (channel and channel not in CHANNELS) or len(industry) > 150:
        raise ValueError("筛选条件无效。")
    c.execute("""CREATE TEMP TABLE industries AS WITH RECURSIVE tags(id, tag, rest) AS (
        SELECT id,'',COALESCE(NULLIF(json_extract(profile,'$.industry'),''),'未填写行业')||'、' FROM merchant
        UNION ALL SELECT id,trim(substr(rest,1,instr(rest,'、')-1)),substr(rest,instr(rest,'、')+1)
        FROM tags WHERE rest!='')
        SELECT DISTINCT id,tag FROM tags WHERE tag!=''""")
    c.execute("CREATE UNIQUE INDEX temp.industry_member ON industries(id,tag)")
    c.execute(
        """CREATE TEMP TABLE scope AS
        WITH sources AS (SELECT guest,MAX(kind='merchant') invited,MAX(kind='agent') agent,
            MIN(created) attributed FROM analytics_acquisition GROUP BY guest)
        SELECT * FROM (SELECT m.id,m.login,m.bound_at,m.bound_surface,
            COALESCE(json_extract(m.profile,'$.businessRole'),'unknown') role,
            CASE WHEN EXISTS(SELECT 1 FROM subscription sub WHERE sub.tenant=m.id
                AND sub.starts<=strftime('%Y-%m-%dT%H:%M:%S','now') AND sub.ends>strftime('%Y-%m-%dT%H:%M:%S','now'))
                THEN 'subscribed' WHEN m.login IS NULL THEN 'guest' ELSE 'standard' END plan,
            COALESCE(NULLIF(json_extract(m.profile,'$.industry'),''),'未填写行业') industry,
            CASE WHEN a.invited AND a.agent THEN 'both' WHEN a.invited THEN 'merchant'
                 WHEN a.agent THEN 'agent' ELSE 'unattributed' END channel,a.attributed
            FROM merchant m LEFT JOIN sources a ON a.guest=m.id) s
        WHERE (?='' OR s.channel=?) AND (?='' OR EXISTS(SELECT 1 FROM industries i WHERE i.id=s.id AND i.tag=?))
            AND (?='' OR s.role=?) AND (?='' OR s.plan=?)""",
        (
            channel,
            channel,
            industry,
            industry,
            args.get("role", ""),
            args.get("role", ""),
            args.get("plan", ""),
            args.get("plan", ""),
        ),
    )
    c.execute("CREATE UNIQUE INDEX temp.scope_id ON scope(id)")


def overview(c, a):
    # Delivery uses completion time (version.created), not the job submission date.
    data = one(
        c,
        f"""SELECT
        (SELECT COUNT(DISTINCT tenant) FROM ({ACTIVITY}) WHERE created>=:s AND created<:e) active,
        (SELECT COUNT(*) FROM (SELECT MIN(created) first FROM ({DELIVERED_WORKS}) GROUP BY tenant)
            WHERE first>=:s AND first<:e) firstWorks,
        (SELECT COUNT(*) FROM (SELECT w.tenant,MIN(w.created) first FROM work w
            WHERE w.kind!='copy' GROUP BY w.tenant) f JOIN analytics_acquisition a ON a.guest=f.tenant
            AND a.kind='merchant' AND a.created<=f.first WHERE first>=:s AND first<:e) referred,
        ((SELECT COUNT(*) FROM version WHERE created>=:s AND created<:e)
         +(SELECT COUNT(*) FROM offline_material WHERE status='delivered' AND created>=:s AND created<:e)) deliveries,
        (SELECT COALESCE(SUM(amount),0) FROM ({CASH}) WHERE stamp>=:s AND stamp<:e) netCents,
        (SELECT SUM(amount) FROM model_bill_ledger WHERE currency='CNY' AND day>=:s AND day<:e) billed,
        (SELECT MAX(day) FROM model_bill_ledger WHERE currency='CNY' AND day>=:s AND day<:e) billDay""",
        a,
    )
    data["trend"] = rows(
        c,
        f"""WITH events AS (
        SELECT substr(bound_at,1,10) day,1 registered,0 delivered,0 paying FROM merchant
        WHERE bound_at>=:s AND bound_at<:e
        UNION ALL SELECT substr(MIN(created),1,10),0,1,0 FROM ({DELIVERED_WORKS}) GROUP BY tenant
        UNION ALL SELECT substr(MIN(paid),1,10),0,0,1 FROM purchase WHERE paid IS NOT NULL GROUP BY tenant)
        SELECT day,SUM(registered) registered,SUM(delivered) delivered,SUM(paying) paying
        FROM events WHERE day>=:s AND day<:e GROUP BY day ORDER BY day""",
        a,
    )
    data["issues"] = issues(c)
    return data


def open_breakers(c):
    return [
        {
            "record": r["platform"],
            "subject": r["kind"],
            "detail": "连续失败，正在冷却",
            "stamp": r["latest"],
        }
        for r in c.execute("""SELECT r.kind,r.platform,(SELECT MAX(created) FROM model_call m
            WHERE m.kind=r.kind AND m.platform=r.platform) latest FROM model_route r""")
        if providers.tripped(c, r["kind"], r["platform"])
    ]


def issues(c):
    # The queue is current even when reviewing an earlier accounting period.
    result = one(
        c,
        """SELECT
        (SELECT COUNT(*) FROM complaint WHERE reply IS NULL) support,
        (SELECT COUNT(*) FROM payment_review WHERE state='pending') payments,
        (SELECT COUNT(*) FROM attribution_review WHERE state='pending') ownership,
        (SELECT COUNT(*) FROM commission WHERE status='recovery_due') recovery,
        (SELECT COUNT(*) FROM cos_object WHERE error IS NOT NULL) storage,
        (SELECT COUNT(*) FROM job WHERE state IN ('queued','running')
            AND julianday('now')-julianday(created)>1.0/24) waiting""",
    )
    result["models"] = len(open_breakers(c))
    return result


def customer_followups(c):
    # This queue is operational (now), independent of the historical reporting window.
    return rows(
        c,
        f"""WITH RECURSIVE activity AS (SELECT tenant,MAX(created) lastActive FROM ({ACTIVITY}) GROUP BY tenant),
        paying AS (SELECT tenant,MAX(paid) lastPaid,SUM(cents) paidCents FROM purchase
            WHERE state='paid' AND cents>0 GROUP BY tenant),
        active_terms(tenant,expires) AS (
            SELECT tenant,ends FROM subscription WHERE julianday(starts)<=julianday('now')
            AND julianday(ends)>julianday('now')
            UNION SELECT s.tenant,s.ends FROM active_terms a JOIN subscription s ON s.tenant=a.tenant
            AND julianday(s.starts)<=julianday(a.expires) AND julianday(s.ends)>julianday(a.expires)),
        plans AS (SELECT tenant,MAX(expires) expires FROM active_terms GROUP BY tenant),
        candidates AS (SELECT s.id tenant,s.login,s.channel,s.bound_at boundAt,a.lastActive,p.lastPaid,
            p.paidCents,plans.expires,
            CASE WHEN julianday(plans.expires)<=julianday('now','+7 days') THEN 'renew'
                 WHEN p.lastPaid IS NOT NULL AND julianday(MAX(p.lastPaid,COALESCE(a.lastActive,p.lastPaid)))
                    <=julianday('now','-14 days') THEN 'inactive'
                 WHEN a.lastActive IS NULL AND p.lastPaid IS NULL
                    AND julianday(s.bound_at) BETWEEN julianday('now','-30 days') AND julianday('now','-3 days')
                    THEN 'activate' END segment
            FROM scope s LEFT JOIN activity a ON a.tenant=s.id LEFT JOIN paying p ON p.tenant=s.id
            LEFT JOIN plans ON plans.tenant=s.id WHERE s.login IS NOT NULL),
        reviewed AS (SELECT q.*,f.note,f.next_day nextDay,COALESCE(f.revision,0) revision,
            COALESCE(f.next_day>date('now'),0) deferred FROM candidates q
            LEFT JOIN merchant_followup f USING(tenant,segment) WHERE q.segment IS NOT NULL),
        ranked AS (SELECT *,COUNT(*) OVER(PARTITION BY segment,deferred) total,
            ROW_NUMBER() OVER(PARTITION BY segment,deferred ORDER BY
                CASE WHEN deferred=1 THEN nextDay END,
                CASE WHEN segment='renew' THEN expires WHEN segment='activate' THEN boundAt END,
                paidCents DESC,login) position FROM reviewed)
        SELECT * FROM ranked WHERE position<=50 ORDER BY segment,position""",
    )


def customer_costs(c, a):
    return rows(
        c,
        f"""WITH tasks AS (
            SELECT j.tenant,COUNT(*) jobs,SUM(j.state='complete') delivered,
                   COUNT(b.amount) billed,SUM(b.amount) cost
            FROM job j LEFT JOIN job_bill b ON b.job=j.id WHERE j.state IN ('complete','failed')
            AND j.created>=:s AND j.created<:e GROUP BY j.tenant),
        cash AS (SELECT tenant,SUM(amount) net FROM ({CASH}) WHERE stamp>=:s AND stamp<:e GROUP BY tenant),
        accounts AS (SELECT s.login,COUNT(*) workspaces,COALESCE(SUM(t.jobs),0) jobs,
            COALESCE(SUM(t.delivered),0) delivered,COALESCE(SUM(t.billed),0) billed,
            SUM(t.cost) cost,COALESCE(SUM(cash.net),0) netCents FROM scope s
            LEFT JOIN tasks t ON t.tenant=s.id LEFT JOIN cash ON cash.tenant=s.id
            WHERE t.jobs IS NOT NULL OR cash.net IS NOT NULL GROUP BY s.login),
        ranked AS (SELECT *,ROW_NUMBER() OVER(PARTITION BY (login IS NULL)
            ORDER BY cost DESC,jobs DESC,netCents DESC,login) position,
            SUM(jobs) OVER() allJobs,SUM(billed) OVER() allBilled FROM accounts)
        SELECT * FROM ranked WHERE position<=50 ORDER BY (login IS NULL),position""",
        a,
    )


def merchants(c, a):
    data = one(
        c,
        f"""SELECT
        (SELECT COUNT(*) FROM scope WHERE bound_at>=:s AND bound_at<:e) registered,
        (SELECT COUNT(*) FROM scope WHERE login IS NOT NULL AND bound_at IS NULL) legacy,
        (SELECT COUNT(DISTINCT j.tenant) FROM job j JOIN scope s ON s.id=j.tenant
            WHERE j.created>=:s AND j.created<:e) creators,
        (SELECT COUNT(DISTINCT m.tenant) FROM merchant_signal m JOIN scope s ON s.id=m.tenant
            WHERE m.signal_type IN ({VALUE_SIGNALS}) AND m.created>=:s AND m.created<:e) advice,
        (SELECT COUNT(*) FROM (SELECT MIN(w.created) first FROM ({DELIVERED_WORKS}) w JOIN scope s ON w.tenant=s.id
            GROUP BY w.tenant) WHERE first>=:s AND first<:e) firstWorks""",
        a,
    )
    data["followups"] = customer_followups(c)
    data["customers"] = customer_costs(c, a)
    data["activation"] = one(
        c,
        f"""WITH cohort AS (SELECT * FROM scope WHERE bound_at>=:s AND bound_at<:e)
        SELECT COUNT(*) registered,
        COALESCE(SUM(EXISTS(SELECT 1 FROM merchant_signal m WHERE m.tenant=s.id AND m.signal_type IN ({VALUE_SIGNALS}))),0) adopted,
        COALESCE(SUM(EXISTS(SELECT 1 FROM analytics_quote q WHERE q.tenant=s.id) OR EXISTS(
            SELECT 1 FROM agent_task a WHERE a.tenant=s.id AND a.quote_id IS NOT NULL)),0) quoted,
        COALESCE(SUM(EXISTS(SELECT 1 FROM job j WHERE j.tenant=s.id)),0) confirmed,
        COALESCE(SUM(EXISTS(SELECT 1 FROM ({DELIVERED_WORKS}) w WHERE w.tenant=s.id)),0) delivered,
        COALESCE(SUM(EXISTS(SELECT 1 FROM purchase p WHERE p.tenant=s.id AND p.paid IS NOT NULL)),0) paying
        FROM cohort s""",
        a,
    )
    data["industries"] = rows(
        c,
        f"""WITH activity AS (SELECT DISTINCT tenant FROM ({ACTIVITY})
        WHERE created>=:s AND created<:e)
        SELECT i.tag industry,COUNT(DISTINCT a.tenant) active,COUNT(DISTINCT w.tenant) creators,
        COUNT(DISTINCT p.tenant) paying FROM scope s JOIN industries i ON i.id=s.id LEFT JOIN activity a ON a.tenant=s.id
        LEFT JOIN (SELECT DISTINCT tenant FROM ({DELIVERED_WORKS}) WHERE created>=:s AND created<:e) w ON w.tenant=s.id
        LEFT JOIN (SELECT DISTINCT tenant FROM purchase WHERE paid>=:s AND paid<:e) p ON p.tenant=s.id
        GROUP BY i.tag HAVING active+creators+paying>0 ORDER BY active DESC,creators DESC""",
        a,
    )
    data["surfaces"] = rows(
        c,
        f"""WITH actions AS (
        SELECT tenant,created,surface FROM job UNION ALL SELECT tenant,created,surface
        FROM merchant_signal WHERE signal_type IN ({VALUE_SIGNALS}))
        SELECT COALESCE(surface,'unknown') surface,COUNT(DISTINCT tenant) active,COUNT(*) actions
        FROM actions JOIN scope s ON s.id=tenant WHERE created>=:s AND created<:e GROUP BY surface""",
        a,
    )
    data["retention"] = rows(
        c,
        f"""WITH activity AS (SELECT tenant,date(created) day FROM ({ACTIVITY})
        GROUP BY tenant,day), firsts AS (SELECT tenant,MIN(day) first FROM activity GROUP BY tenant),
        flags AS (SELECT f.tenant,f.first,
            MAX(a.day BETWEEN date(f.first,'+7 days') AND date(f.first,'+13 days')) week2,
            MAX(a.day BETWEEN date(f.first,'+21 days') AND date(f.first,'+27 days')) week4
            FROM firsts f JOIN scope s ON s.id=f.tenant JOIN activity a ON a.tenant=f.tenant
            AND a.day BETWEEN f.first AND date(f.first,'+27 days')
            WHERE f.first>=:s AND f.first<:e GROUP BY f.tenant)
        SELECT date(first,'-6 days','weekday 1') week, COUNT(*) activated,
            COUNT(CASE WHEN date(first,'+13 days')<date('now') THEN 1 END) eligible2,
            SUM(CASE WHEN date(first,'+13 days')<date('now') THEN week2 ELSE 0 END) retained2,
            COUNT(CASE WHEN date(first,'+27 days')<date('now') THEN 1 END) eligible4,
            SUM(CASE WHEN date(first,'+27 days')<date('now') THEN week4 ELSE 0 END) retained4
        FROM flags GROUP BY week ORDER BY week DESC""",
        a,
    )
    return data


def growth(c, a):
    # Outcomes belong to one acquisition cohort. The following calendar month is measured
    # independently of the acquisition date filter, and only complete months are comparable.
    c.execute(
        """CREATE TEMP TABLE acquired AS SELECT * FROM scope
        WHERE attributed>=:s AND attributed<:e""",
        a,
    )
    c.execute("CREATE UNIQUE INDEX temp.acquired_id ON acquired(id)")
    data = {}
    data["channels"] = rows(
        c,
        f"""WITH customers AS (
        SELECT s.*, (SELECT MIN(created) FROM work WHERE tenant=s.id AND kind!='copy'
            AND created>=s.attributed) firstWork,
            (SELECT MIN(paid) FROM purchase WHERE tenant=s.id AND paid>=s.attributed) firstPay
        FROM acquired s)
        SELECT channel,COUNT(*) bound,COUNT(firstWork) activated,COUNT(firstPay) paying,
        SUM(EXISTS(SELECT 1 FROM purchase p WHERE p.tenant=s.id AND p.paid>=s.firstPay GROUP BY tenant HAVING COUNT(*)>1)) repaid,
        SUM(EXISTS(SELECT 1 FROM analytics_acquisition a WHERE a.owner=s.id AND a.kind='merchant'
            AND a.created>=s.attributed AND julianday(a.created)<julianday(s.attributed)+30)) reinviters,
        COUNT(CASE WHEN date(attributed,'start of month','+2 months')<=date('now') THEN 1 END) mature,
        SUM(CASE WHEN date(attributed,'start of month','+2 months')<=date('now') THEN EXISTS(
            SELECT 1 FROM ({ACTIVITY}) a WHERE a.tenant=s.id AND a.created>=date(s.attributed,'start of month','+1 month')
            AND a.created<date(s.attributed,'start of month','+2 months')) ELSE 0 END) retained,
        SUM(COALESCE((SELECT SUM(amount) FROM ({CASH}) p WHERE p.tenant=s.id AND p.stamp>=s.attributed),0)) netCents,
        SUM(COALESCE((SELECT SUM(cm.amount) FROM commission cm JOIN purchase p ON p.id=cm.order_id
            WHERE cm.guest=s.id AND p.paid>=s.attributed AND cm.status IN ('pending','settled')),0)) commission,
        SUM((SELECT COUNT(*) FROM job j WHERE j.tenant=s.id AND j.created>=s.attributed AND j.state IN ('complete','failed'))) jobs,
        SUM((SELECT COUNT(*) FROM job j JOIN job_bill b ON b.job=j.id WHERE j.tenant=s.id AND j.created>=s.attributed AND j.state IN ('complete','failed'))) reconciled,
        SUM((SELECT SUM(b.amount) FROM job j JOIN job_bill b ON b.job=j.id WHERE j.tenant=s.id AND j.created>=s.attributed AND j.state IN ('complete','failed'))) cost
        FROM customers s GROUP BY channel ORDER BY bound DESC""",
        a,
    )
    data["touches"] = rows(
        c,
        """SELECT event,surface,kind,COUNT(DISTINCT tenant) people
        FROM promotion_touch WHERE day>=:s AND day<:e GROUP BY event,surface,kind ORDER BY people DESC""",
        a,
    )
    data["agents"] = rows(
        c,
        """SELECT COALESCE(m.login,cm.owner) owner,COALESCE(t.login,'—') team,
        COUNT(DISTINCT cm.guest) paying,COUNT(*) orders,SUM(CASE WHEN p.state='paid' THEN p.cents ELSE 0 END) netCents,
        SUM(CASE WHEN cm.status IN ('pending','settled') THEN cm.amount ELSE 0 END) commission,
        SUM(CASE WHEN cm.status='recovery_due' THEN cm.amount ELSE 0 END) recovery
        FROM commission cm JOIN purchase p ON p.id=cm.order_id JOIN scope s ON s.id=cm.guest
        LEFT JOIN merchant m ON m.id=cm.owner LEFT JOIN merchant t ON t.id=cm.team
        WHERE p.paid>=:s AND p.paid<:e GROUP BY cm.owner,cm.team ORDER BY netCents DESC LIMIT 100""",
        a,
    )
    data["rewards"] = rows(
        c,
        """SELECT r.stage, COUNT(*) reached,
        SUM(r.issued) issued,
        SUM(CASE WHEN r.issued=1 THEN COALESCE(json_extract(r.snapshot,'$.'||r.stage||'Owner'),0)
            +COALESCE(json_extract(r.snapshot,'$.'||r.stage||'Guest'),0) ELSE 0 END) credits
         ,SUM(COALESCE((SELECT SUM(e.amount) FROM credit_lot l JOIN credit_event e ON e.lot=l.id
            WHERE l.ref IN ('invite:'||r.guest||':'||r.stage||':Owner','invite:'||r.guest||':'||r.stage||':Guest')
            AND e.action='consume'),0)) consumed FROM reward_stage r JOIN acquired s ON s.id=r.guest GROUP BY stage""",
        a,
    )
    data["fission"] = one(
        c,
        """WITH eligible AS (SELECT * FROM acquired
        WHERE date(attributed,'+30 days')<=date('now')), referral AS (
        SELECT e.id owner,a.guest FROM eligible e JOIN analytics_acquisition a ON a.owner=e.id AND a.kind='merchant'
        WHERE a.created>=e.attributed AND julianday(a.created)<julianday(e.attributed)+30
        AND EXISTS(SELECT 1 FROM work w WHERE w.tenant=a.guest AND w.kind!='copy' AND w.created>=a.created
        AND julianday(w.created)<julianday(e.attributed)+30))
        SELECT (SELECT COUNT(*) FROM eligible) eligible,COUNT(DISTINCT guest) activated FROM referral""",
        a,
    )
    return data


def models(c, a):
    filt = """AND (:platform='' OR platform=:platform) AND (:kind='' OR kind=:kind)
        AND (:model='' OR model=:model)"""
    select_calls = "SELECT * FROM model_call WHERE day>=:s AND day<:e " + filt
    select_bills = "SELECT * FROM model_bill_ledger WHERE day>=:s AND day<:e " + filt
    data = {}
    data["usage"] = rows(
        c,
        f"""WITH ranked AS (SELECT *,
        ROW_NUMBER() OVER(PARTITION BY platform,model,kind ORDER BY ms,id) position,
        COUNT(*) OVER(PARTITION BY platform,model,kind) n FROM ({select_calls}))
        SELECT platform,model,kind,COUNT(*) calls,SUM(ok) ok,SUM(input_tokens) inputTokens,
        SUM(output_tokens) outputTokens,COUNT(input_tokens) tokenReports,
        AVG(CASE WHEN position IN ((n+1)/2,(n+2)/2) THEN ms END) medianMs,
        MAX(CASE WHEN position=(95*n+99)/100 THEN ms END) p95Ms,
        SUM(CASE WHEN kind IN ('image','edit') THEN ok END) images,SUM(video_seconds) videoSeconds,
        SUM(CASE WHEN origin!='test' THEN backup_used END) backup,SUM(retried) retry
        FROM ranked GROUP BY platform,model,kind ORDER BY calls DESC,platform,model""",
        a,
    )
    data["bills"] = rows(
        c,
        f"""SELECT platform,model,kind,currency,SUM(amount) amount,
        COUNT(*) days,MAX(day) lastDay,GROUP_CONCAT(DISTINCT origin) origins FROM ({select_bills}) GROUP BY platform,model,kind,currency
        ORDER BY currency,amount DESC""",
        a,
    )
    start, end = (dt.date.fromisoformat(a[k]) for k in ("s", "e"))
    prev = dt.date.fromordinal(max(1, start.toordinal() - (end - start).days))
    data["previousStart"] = str(prev)
    data["previousEnd"] = str(dt.date.fromordinal(max(1, start.toordinal() - 1)))
    data["billChanges"] = rows(
        c,
        f"""SELECT platform,model,currency,
        SUM(CASE WHEN day>=:s THEN amount END) current,
        SUM(CASE WHEN day<:s THEN amount END) previous,
        COUNT(DISTINCT CASE WHEN day>=:s THEN day END) currentDays,
        COUNT(DISTINCT CASE WHEN day<:s THEN day END) previousDays
        FROM model_bill_ledger WHERE day>=:previous AND day<:e {filt} GROUP BY platform,model,currency
        ORDER BY currency,(current-previous) DESC,current DESC,previous DESC,model,platform""",
        {**a, "previous": str(prev)},
    )
    data["dailyBills"] = rows(
        c,
        f"""SELECT day,currency,SUM(amount) amount FROM ({select_bills})
            GROUP BY day,currency ORDER BY day,currency""",
        a,
    )
    data["reasons"] = rows(
        c,
        f"""SELECT COALESCE(error,'unknown') reason,kind,COUNT(*) calls
        FROM ({select_calls}) WHERE ok=0 GROUP BY reason,kind ORDER BY calls DESC LIMIT 20""",
        a,
    )
    data["purposes"] = rows(
        c,
        f"""SELECT COALESCE(origin,'unknown') origin,COUNT(*) calls,
        SUM(retried) retry FROM ({select_calls}) GROUP BY origin ORDER BY calls DESC""",
        a,
    )
    data["jobs"] = rows(
        c,
        f"""SELECT m.job id, COALESCE(mer.login,'体验工作室') merchant,
        json_extract(j.spec,'$.kind') kind, j.state, COUNT(*) calls, SUM(m.ok=0) failed,
        b.amount cost FROM ({select_calls}) m JOIN job j ON j.id=m.job
        LEFT JOIN merchant mer ON mer.id=j.tenant LEFT JOIN job_bill b ON b.job=j.id
        GROUP BY m.job ORDER BY failed DESC,calls DESC,m.job LIMIT 40""",
        a,
    )
    data["days"] = rows(
        c,
        f"""WITH daily AS (SELECT day,COUNT(*) calls,SUM(ok=0) failed,NULL cny
        FROM ({select_calls}) GROUP BY day UNION ALL SELECT day,0,0,SUM(CASE WHEN currency='CNY' THEN amount END)
        FROM ({select_bills}) GROUP BY day)
        SELECT day,SUM(calls) calls,SUM(failed) failed,SUM(cny) cny FROM daily GROUP BY day ORDER BY day DESC""",
        a,
    )
    data["budget"] = one(
        c,
        """SELECT (SELECT amount FROM provider_reserve WHERE day=date('now')) reserved""",
    )
    data["budget"]["limit"] = costs.budget()
    data["billSync"] = rows(c, "SELECT platform,state,message,success,attempt FROM provider_bill_sync ORDER BY platform")
    data["choices"] = rows(
        c,
        """SELECT platform,model,kind FROM model_call WHERE day>=:s AND day<:e
        UNION SELECT platform,model,kind FROM model_bill_ledger WHERE day>=:s AND day<:e ORDER BY 1,2,3""",
        a,
    )
    data["units"] = rows(
        c,
        """SELECT json_extract(j.spec,'$.kind') kind,
        COALESCE(json_extract(j.spec,'$.plan.output.duration'),json_extract(j.spec,'$.plan.duration')) duration,
        COUNT(*) jobs,COUNT(b.job) billed,SUM(j.state='complete') delivered,SUM(b.amount) cost
        FROM job j LEFT JOIN job_bill b ON b.job=j.id WHERE j.created>=:s AND j.created<:e
        AND j.state IN ('complete','failed') GROUP BY kind,duration ORDER BY jobs DESC""",
        a,
    )
    return data


def delivery(c, a):
    data = {}
    data["kinds"] = rows(
        c,
        """SELECT json_extract(j.spec,'$.kind') kind,COUNT(*) submitted,
        SUM(j.state='complete') complete,SUM(j.state='failed') failed,SUM(j.version>1) revisions,
        SUM(j.state IN ('running','queued')) open,
        ROUND(AVG((julianday(v.created)-julianday(j.created))*86400)) meanSeconds
        FROM job j LEFT JOIN version v ON v.work=j.work AND v.n=j.version AND j.state='complete'
        WHERE j.created>=:s AND j.created<:e GROUP BY kind ORDER BY submitted DESC""",
        a,
    )
    data["materials"] = rows(
        c,
        """SELECT spec_kind kind,COUNT(*) total FROM offline_material
        WHERE created>=:s AND created<:e GROUP BY spec_kind ORDER BY total DESC""",
        a,
    )
    data["blind"] = merchant_blind.summary(
        rows(
            c,
            """SELECT rowid sequence,work,result,submitted
        FROM merchant_blind_review WHERE source='merchant' AND submitted>=:s AND submitted<:e""",
            a,
        )
    )
    data["quotes"] = one(
        c,
        """SELECT COUNT(*) demands,COUNT(quote_id) quoted,COUNT(run) confirmed
        FROM agent_task WHERE created>=:s AND created<:e""",
        a,
    )
    data["recent"] = rows(
        c,
        """SELECT j.id,COALESCE(m.login,'体验工作室') merchant,
        json_extract(j.spec,'$.kind') kind,j.state,j.created,j.stage
        FROM job j LEFT JOIN merchant m ON m.id=j.tenant
        WHERE j.created>=:s AND j.created<:e ORDER BY j.created DESC,j.rowid DESC LIMIT 40""",
        a,
    )
    return data


def finance(c, a):
    data = {}
    data["sales"] = rows(
        c,
        f"""WITH payments AS (
        SELECT p.id,p.tenant,p.paid,p.cents,CASE WHEN json_extract(snapshot,'$.cycle')='pack' THEN 'pack'
        WHEN ROW_NUMBER() OVER(PARTITION BY tenant ORDER BY paid,rowid)=1 THEN 'first' ELSE 'repeat' END kind
        FROM purchase p WHERE paid IS NOT NULL), flow AS (
        SELECT id,kind,paid stamp,cents amount,'payment' event FROM payments UNION ALL
        SELECT p.id,p.kind,r.refunded,-p.cents,'refund' FROM payments p JOIN ({REFUNDS}) r ON r.id=p.id)
        SELECT kind,COUNT(CASE WHEN event='payment' THEN 1 END) orders,
        SUM(CASE WHEN event='payment' THEN amount ELSE 0 END) received,
        SUM(CASE WHEN event='refund' THEN -amount ELSE 0 END) refunded,SUM(amount) net
        FROM flow WHERE stamp>=:s AND stamp<:e GROUP BY kind""",
        a,
    )
    data["credits"] = rows(
        c,
        """WITH flows AS (
        SELECT l.source,'grant' action,d.delta amount FROM ledger d JOIN credit_lot l
        ON l.tenant=d.tenant AND l.ref=d.job WHERE d.created>=:s AND d.created<:e AND d.delta>=0
        UNION ALL SELECT l.source,e.action,e.amount FROM credit_event e JOIN credit_lot l ON l.id=e.lot
        WHERE e.created>=:s AND e.created<:e
        UNION ALL SELECT l.source,'expire',-d.delta FROM ledger d JOIN credit_lot l ON l.tenant=d.tenant
        AND d.note='积分到期 · '||l.ref WHERE d.created>=:s AND d.created<:e AND d.delta<0)
        SELECT source,SUM(CASE WHEN action='grant' THEN amount ELSE 0 END) granted,
        SUM(CASE WHEN action='consume' THEN amount ELSE 0 END) consumed,
        SUM(CASE WHEN action='reserve' THEN amount ELSE 0 END) reserved,
        SUM(CASE WHEN action='release' THEN amount ELSE 0 END) released,
        SUM(CASE WHEN action='expire' THEN amount ELSE 0 END) expired
        FROM flows GROUP BY source ORDER BY granted DESC,consumed DESC""",
        a,
    )
    data["commissions"] = rows(
        c,
        """SELECT status,COUNT(*) orders,SUM(amount) cents FROM commission cm
        JOIN purchase p ON p.id=cm.order_id WHERE p.paid>=:s AND p.paid<:e
        GROUP BY status ORDER BY cents DESC""",
        a,
    )
    return data


ISSUE_QUERIES = {
    "waiting": (
        "等待超过一小时的任务",
        """SELECT j.id record,COALESCE(m.login,'体验工作室') subject,
        COALESCE(j.stage,j.state) detail,j.created stamp FROM job j LEFT JOIN merchant m ON m.id=j.tenant
        WHERE j.state IN ('running','queued') AND julianday('now')-julianday(j.created)>1.0/24""",
    ),
    "support": (
        "待回复的商家反馈",
        """SELECT c.id record,COALESCE(m.login,'体验工作室') subject,
        '待回复' detail,c.created stamp FROM complaint c LEFT JOIN merchant m ON m.id=c.tenant WHERE reply IS NULL""",
    ),
    "payments": (
        "待核对付款",
        """SELECT p.id record,COALESCE(m.login,'体验工作室') subject,
        pr.reason detail,p.paid stamp FROM payment_review pr JOIN purchase p ON p.id=pr.order_id
        LEFT JOIN merchant m ON m.id=p.tenant WHERE pr.state='pending'""",
    ),
    "ownership": (
        "待核查推广归属",
        """SELECT r.id record,COALESCE(m.login,'体验工作室') subject,
        '归属待核查' detail,r.created stamp FROM attribution_review r LEFT JOIN merchant m ON m.id=r.guest
        WHERE r.state='pending'""",
    ),
    "recovery": (
        "待追回佣金",
        """SELECT cm.order_id record,COALESCE(m.login,cm.owner) subject,
        printf('待追回 ¥%.2f',cm.amount/100.0) detail,p.paid stamp FROM commission cm
        JOIN purchase p ON p.id=cm.order_id LEFT JOIN merchant m ON m.id=cm.owner WHERE cm.status='recovery_due'""",
    ),
    "storage": (
        "云文件同步异常",
        """SELECT key record,bucket subject,'已尝试 '||attempts||' 次' detail,
        NULL stamp FROM cos_object WHERE error IS NOT NULL""",
    ),
}


def issue_details(c, issue):
    if issue == "models":
        return {"title": "正在冷却的模型连接", "rows": open_breakers(c)}
    if issue not in ISSUE_QUERIES:
        return None
    title, query = ISSUE_QUERIES[issue]
    return {"title": title, "rows": rows(c, query + " ORDER BY stamp LIMIT 100")}


def record_quote(tenant, flow):
    with db(True) as c:
        c.execute(
            "INSERT OR IGNORE INTO analytics_quote VALUES(?,?,?,?)",
            (tenant, now()[:10], flow, surface() or "unknown"),
        )


def operations(c, a):
    return {
        "issues": issues(c),
        "assistant": agent_store.metrics(c),
        "effects": rows(
            c,
            """SELECT e.work,e.n,
        w.kind,e.views,e.clicks,e.inquiries,e.visits,e.source FROM effect e JOIN version v ON v.work=e.work AND v.n=e.n
        JOIN work w ON w.id=e.work WHERE v.created>=:s AND v.created<:e ORDER BY v.created DESC LIMIT 50""",
            a,
        ),
        "details": issue_details(c, a.get("issue", "")),
        "signals": rows(
            c,
            """SELECT kind,signal_type event,COUNT(*) total,
        COUNT(DISTINCT tenant) merchants FROM merchant_signal WHERE created>=:s AND created<:e
        GROUP BY kind,signal_type ORDER BY total DESC LIMIT 30""",
            a,
        ),
        "governance": one(
            c,
            """SELECT (SELECT COUNT(*) FROM cases WHERE status='pending') casesPending,
        (SELECT COUNT(*) FROM knowledge_asset WHERE review_status='pending') knowledgePending,
        (SELECT COUNT(*) FROM skill_version WHERE status='pilot') skillPilot,
        (SELECT COUNT(*) FROM rules WHERE status='pilot') rulePilot""",
        ),
        "actions": rows(
            c,
            """SELECT action,COUNT(*) total,MAX(created) latest FROM audit
        WHERE created>=:s AND created<:e GROUP BY action ORDER BY latest DESC LIMIT 25""",
            a,
        ),
    }


def report(c, page, query):
    today = dt.datetime.now(dt.UTC).date()
    start = dt.date.fromisoformat(query.get("start", str(today)))
    end = dt.date.fromisoformat(query.get("end", str(today)))
    if not start <= end <= today or (end - start).days > 365:
        raise ValueError("请选择一年内的有效日期范围。")
    a = {
        "s": str(start),
        "e": str(end + dt.timedelta(days=1)),
        **{key: query.get(key, "") for key in ("model", "platform", "kind", "issue")},
    }
    if page in ("growth", "merchants"):
        scope(c, query)
    result = {
        "overview": overview,
        "merchants": merchants,
        "growth": growth,
        "delivery": delivery,
        "models": models,
        "finance": finance,
        "operations": operations,
    }[page](c, a)
    result["trackingSince"] = c.execute("SELECT stamp FROM analytics_start").fetchone()[
        0
    ]
    if page == "merchants" and str(end) < result["trackingSince"][:10]:
        result["registered"] = None
        result["activation"] = None
    if page in ("growth", "merchants"):
        result["industryOptions"] = [
            r[0]
            for r in c.execute("""SELECT DISTINCT tag FROM industries ORDER BY tag""")
        ]
    return result


def register(app, services):
    with db() as c:
        if "surface" not in {
            r["name"] for r in c.execute("PRAGMA table_info(merchant_signal)")
        }:
            c.execute("ALTER TABLE merchant_signal ADD COLUMN surface TEXT")
        initialize(c)

    @app.get("/api/admin/analytics/<page>")
    def analytics_report(page):
        services["require_admin"]()
        if page not in PAGES:
            abort(404)
        with db() as c:
            c.execute("BEGIN")
            return jsonify(report(c, page, request.args))

    @app.post("/api/admin/merchant-followup")
    def save_followup():
        services["require_admin"]()
        actor = services["reqtenant"]()
        data = services["body"]()
        note, segment, revision = (
            data.get("note"),
            data.get("segment"),
            data.get("revision"),
        )
        if (
            segment not in ("renew", "inactive", "activate")
            or type(revision) is not int
            or revision < 0
            or not isinstance(note, str)
            or not 1 <= len(note.strip()) <= 500
        ):
            raise ValueError("请填写 1 至 500 字的跟进结果。")
        if not isinstance(data.get("tenant"), str):
            raise ValueError("请选择已绑定的商家。")
        try:
            due = dt.date.fromisoformat(str(data.get("nextDay", "")))
        except ValueError:
            raise ValueError("请填写有效的回访日期。") from None
        if due <= dt.datetime.now(dt.UTC).date():
            raise ValueError("下次回访请选择明天或之后的日期。")
        with db(True) as c:
            merchant = c.execute(
                "SELECT id FROM merchant WHERE id=? AND login IS NOT NULL",
                (data.get("tenant"),),
            ).fetchone()
            if not merchant:
                abort(404, description="找不到该已绑定商家。")
            key = (merchant["id"], segment)
            old = c.execute(
                "SELECT * FROM merchant_followup WHERE tenant=? AND segment=?", key
            ).fetchone()
            if revision != (old["revision"] if old else 0):
                if old and old["note"] == note.strip() and old["next_day"] == str(due):
                    return jsonify(ok=True)
                abort(409, description="已有新的跟进记录，请刷新名单后再编辑。")
            c.execute(
                """INSERT INTO merchant_followup VALUES(?,?,?,?,?,?)
                         ON CONFLICT(tenant,segment) DO UPDATE SET note=excluded.note,
                         next_day=excluded.next_day,updated=excluded.updated,revision=excluded.revision""",
                (*key, note.strip(), str(due), now(), revision + 1),
            )
            audit(c, actor, "记录商家跟进", merchant["id"])
        return jsonify(ok=True)

    @app.post("/api/promotion/touch")
    def promotion_touch():
        from .growth import combined_channel

        payload = services["body"]()
        event, code, channel = (
            services["string"](payload.get(k), 64)
            for k in ("event", "invite", "channel")
        )
        entry = surface()
        if event not in ("open", "copy", "share") or not entry or not code:
            raise ValueError("推广事件无效。")
        tenant = services["reqtenant"]()
        with db(True) as c:
            link = c.execute(
                "SELECT owner,kind FROM promotion_code WHERE code=?", (code,)
            ).fetchone()
            if (
                link
                and (
                    not channel
                    or (
                        link["kind"] == "merchant"
                        and combined_channel(c, link["owner"]) == channel
                    )
                )
                and (event == "open") == (tenant != link["owner"])
            ):
                c.execute(
                    """INSERT OR IGNORE INTO promotion_touch VALUES(?,?,?,?,?,?,?,?)""",
                    (
                        now()[:10],
                        tenant,
                        event,
                        entry,
                        code,
                        channel,
                        link["owner"],
                        "both" if channel else link["kind"],
                    ),
                )
        return jsonify(ok=True)
