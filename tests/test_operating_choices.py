"""Merchant decisions and customer-facing proof, through both client transports."""
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4
from test_workflows import post, studio
from server.industries import INDUSTRY_PRESETS

LABELS = {i["id"]: i["label"] for i in INDUSTRY_PRESETS}


class Operations(TestCase):
    def shop(self, code, native=False):
        self.c = studio.app.test_client()
        if native:
            self.c.environ_base['HTTP_X_TRUPIC_NATIVE'] = '1'
        self.c.get('/api/state')
        post(self.c, 'agent/profile/quick', businessRole='store_owner', industry=LABELS[code])
        self.chat = 'agent/conversations/' + post(self.c, 'agent/conversations').json['id'] + '/messages'

    def ask(self, question, key=None):
        with patch('server.model.route', return_value={'url': '', 'model': ''}):
            result = post(self.c, self.chat, text=question, requestKey=key or uuid4().hex)
        self.assertEqual(result.status_code, 200, str(result.json)[:220])
        return result.json['messages'][-1]['card']

    def test_operating_questions(self):
        for native in (True, False):
            for code, query, cue in [
                ('fresh_food', '今天进了200斤草莓，到了下午还剩80斤，明天又要到货，怎么办？', '到货|减量'),
                ('hotpot', '晚市已经坐满了，午市只有三成上座率，这周还要不要做全店八折？', '午市'),
                ('tea', '新客进店总说不懂茶，试了一口就走。我应该先改茶单还是先改接待方式？', '接待'),
                ('bakery', '今天可颂剩了24个，平时卖16，成本6块，离打烊还有两小时，怎么卖又不伤明天的原价？', '原价'),
            ]:
                with self.subTest(code=code, native=native):
                    self.shop(code, native)
                    c = self.ask(query)
                    self.assertRegex(c.get('sayDirectly', ''), cue)
                    self.assertNotIn('夹层', c['sayDirectly'])
                    self.assertTrue(c['businessAction']['internal'])

    def test_product_beats_industry_seed_across_home_and_consult(self):
        self.shop('tea')
        for role in ('store_owner', 'staff_sales', 'solo_advisor'):
            home = post(self.c, 'agent/profile/quick', businessRole=role,
                        industry=LABELS['tea'], product='永川秀芽').json
            for offset in range(2):
                recs = home['recommendations']
                self.assertIn('永川秀芽', recs[0]['title'])
                for rec in recs:
                    self.assertNotIn('普洱', rec['copyText'] + rec['title'])
                if not offset and role != 'solo_advisor':
                    args = {k: recs[0][k] for k in ('mode','homeKey','homeOffset','query')}
                    with patch('server.model.route', return_value={'url': '', 'model': ''}):
                        resp = post(self.c, 'agent/consult', requestKey=uuid4().hex, **args)
                    self.assertEqual(resp.status_code, 200, str(resp.json)[:200])
                    card = resp.json['conversation']['messages'][-1]['card']
                    self.assertNotIn('普洱', card['title'] + card.get('socialPost', ''))
                home = self.c.get('/api/agent?refresh=1').json

    def test_clarify_free_then_calculate(self):
        self.shop('fruit')
        key = uuid4().hex
        q = '草莓还剩80斤，明天又要到货了，咋办'
        before = self.c.get('/api/agent').json['consultQuota']
        c = self.ask(q, key)
        self.assertEqual(c['consultUnits'], 0)
        self.assertEqual(self.ask(q, key), c)
        self.assertEqual(self.c.get('/api/agent').json['consultQuota'], before)
        self.assertIn('50斤', self.ask('到打烊还能卖30斤')['sayDirectly'])

    def test_shift_inventory_and_role_boundaries(self):
        self.shop('bakery')
        post(self.c,'agent/profile/quick',industry=LABELS['bakery'],businessRole='staff_sales')
        result = self.ask('可颂还剩24个，到打烊还能卖10个，明天又有新货，怎么处理？')
        self.assertIn('14个',result['sayDirectly'])
        self.assertIn('负责人确认',result['sayDirectly'])
        self.shop('coffee')
        post(self.c,'agent/profile/quick',industry=LABELS['coffee'],businessRole='solo_advisor')
        self.assertEqual(self.ask('生意没起色怎么办？')['consultUnits'],0)
        self.assertIn('档期', self.ask('没人来')['sayDirectly'])
        self.shop('beauty')
        card = self.ask('明天下午两位顾客突然取消预约，我空了三个小时。不想打折，应该先做什么？')
        self.assertIn('180 分钟',card['highlight'])
        self.assertIn('候补',card['highlight'])

    def test_no_empty_reservation_card_or_lost_terms(self):
        self.shop('tea')
        for invalid in (dict(specKind='business_card', title='青溪茶铺', subtitle='茶席预约', details='请先预约'),
                        dict(specKind='board', title='试茶', details='茶'*241)):
            r = post(self.c, 'agent/materials/quote', **invalid)
            self.assertEqual(r.status_code, 400)
        for kind, title, sub, info in [
            ('business_card', '青溪茶铺', '茶席预约', '请到前台预约'),
            ('table_card', '两人套餐', '周五晚市', '仅限堂食，不与其他优惠同享'),
            ('board', '周五双人火锅', '满100元减20元', '本周五17点至19点\n仅限堂食，每桌限一次')]:
            r = post(self.c, 'agent/materials/quote', specKind=kind, title=title, subtitle=sub, details=info)
            self.assertEqual(r.status_code, 200, str(r.json)[:160])
            self.assertTrue(r.json['previewDataUrl'])
            p = post(self.c, 'agent/materials/produce', quote=r.json['quote'], confirmedCost=r.json['cost'], requestKey=uuid4().hex)
            self.assertEqual(p.status_code, 200, str(p.json)[:160])
            self.assertEqual(p.json['material']['report']['printedText'], [title, sub, info])

    def test_each_industry_separates_proof_from_advice(self):
        titles, responses = set(), set()
        for i, code in enumerate(LABELS):
            with self.subTest(code=code):
                self.shop(code, i % 2)
                specs = self.c.get('/api/agent/materials/specs').json['specs']
                board = next(s for s in specs if s['kind'] == 'board')['drafts'][0]
                titles.add(board['title'])
                card = self.ask(['来问的人不少，成交率很低，先改哪儿？', '顾客看了就走咋整？', '最近问了就没下文，我先查什么？'][i % 3])
                self.assertTrue(card['businessAction']['internal'])
                self.assertNotIn(card['sayDirectly'], str(board))
                responses.add(card['sayDirectly'])
                self.assertIn(board['details'], self.ask('那具体怎么做？')['sayDirectly'])
        self.assertEqual(len(titles), len(LABELS))
        self.assertEqual(len(responses), len(LABELS))

    def test_screenshot_diagnosis_does_not_promise_replies_or_charge_for_unreadable(self):
        from io import BytesIO
        from PIL import Image
        self.shop('coffee', True)
        buf = BytesIO()
        Image.new("RGB", (70, 80), "white").save(buf, "PNG")
        buf.seek(0)
        asset = self.c.post('/api/assets',data={'image':(buf,'redacted.png'),'authorized':'true'},
                            content_type='multipart/form-data').json["id"]
        args = dict(analysisOnly=True, reviewedScreenshot=True, asset=asset,
                    conversation=self.chat.split('/')[2], requestKey=uuid4().hex)
        before = self.c.get('/api/agent').json['consultQuota']
        def analyze():
            response = post(self.c,'agent/consult/screenshot',**args)
            self.assertEqual(response.status_code,200,str(response.json)[:180])
            return response.json['card']
        with patch('server.model.route',return_value={'url':'','model':''}):
            unreadable = analyze()
            self.assertEqual(analyze(), unreadable)
            self.assertEqual(unreadable['consultUnits'],0)
            self.assertFalse(unreadable['replies'])
            self.assertEqual(self.c.get('/api/agent').json['consultQuota'],before)
        args['requestKey'] = uuid4().hex
        vision = dict(customerConcern='问两款豆子价格差异',
                      diagnosis=dict(bottleneck='两包克重未知',nextMove='先对照每包克重再比单价'),
                      replies=[{'text':'不要直接发给客人'}]*2)
        with patch('server.model.route',return_value={'url':'local','model':'fake'}), \
             patch('server.model.routed_chat', return_value=(vision,'fake')):
            result = analyze()
            self.assertEqual(result['consultUnits'],1)
            self.assertEqual(result['diagnosis'],vision['diagnosis'])
            self.assertNotIn('不要直接发给客人',str(result))
            self.assertFalse(result['replies'])

    def test_alert_keeps_distinct_offers_linked_without_overwriting(self):
        self.shop('hotpot')
        cid = self.chat.split('/')[2]
        offers = ['满100元减20元', '满120元减20元']
        for offer in offers:
            quote = post(self.c, 'agent/materials/quote', specKind='board', title='双人火锅', subtitle=offer).json
            post(self.c, 'agent/materials/produce', quote=quote['quote'], confirmedCost=quote['cost'],
                 requestKey=uuid4().hex, conversation=cid)
        groups = self.c.get('/api/agent/promotions').json['groups']
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]['conversation'], cid)
        self.assertTrue(groups[0]['checkOffers'])
        self.assertCountEqual([f['offerText'] for f in groups[0]['items']], offers)

    def test_default_art_directions_avoid_wrong_products(self):
        # Exercise the quote renderer, not just the copy catalogue.
        import base64, io
        from PIL import Image
        backgrounds = set()
        for code in ('bakery', 'coffee', 'beauty', 'seafood', 'ai', 'fruit', 'cars', 'interior'):
            self.shop(code)
            drafts = self.c.get('/api/agent/materials/specs').json['specs']
            values = next(s for s in drafts if s['kind'] == 'board')['drafts'][0]
            r = post(self.c,'agent/materials/quote',specKind='board',**values).json
            image = Image.open(io.BytesIO(base64.b64decode(r['previewDataUrl'].split(',')[1])))
            backgrounds.add(image.getpixel((10,10)))
            self.assertTrue(r['preflight']['warnings'])
        self.assertEqual(len(backgrounds),8)

    def test_library_is_private_and_review_is_optional(self):
        self.shop('tea', True)
        q = post(self.c,'agent/materials/quote',specKind='board',title='永川秀芽',details='欢迎到店选茶').json
        post(self.c,'agent/materials/produce',quote=q['quote'],confirmedCost=q['cost'],requestKey=uuid4().hex)
        archive = self.c.get('/api/agent/promotions').json
        item = archive['groups'][0]['items'][0]
        self.assertIsNone(item['review'])
        self.assertEqual(self.c.get(item['pdf']).status_code, 200)
        self.assertIn('试饮', archive['question'])
        req = dict(workspace=archive['workspace'],source=item['source'],due=archive['suggestedDue'])
        quota = self.c.get('/api/agent').json['consultQuota']
        def save():
            response = post(self.c, 'agent/promotions', **req)
            self.assertEqual(response.status_code, 200, response.json.get('error'))
            return response.json['groups'][0]['items'][0]['review']
        draft = save()
        self.assertEqual(draft, save())
        self.assertEqual(draft['status'], '待处理')
        self.assertEqual(len(self.c.get('/api/agent/business-todos').json['items']), 1)
        req.update(outcome='试饮5人，2人点单。保留先试再选。', revision=draft['revision'])
        result = save()
        self.assertEqual(result, save())
        self.assertEqual(result['status'], '已完成')
        self.assertEqual(result['outcome'], req['outcome'])
        self.assertFalse(self.c.get('/api/agent/business-todos').json['items'])
        req.update(outcome='旧版覆盖')
        self.assertEqual(post(self.c,'agent/promotions',**req).status_code,409)
        self.assertEqual(self.c.get('/api/agent').json['consultQuota'],quota)
        self.shop('fruit')
        self.assertFalse(self.c.get('/api/agent/promotions').json['groups'])
        self.assertEqual(post(self.c,'agent/promotions',**req).status_code,409)

    def test_artwork_delivery_keeps_context_and_conditions(self):
        from server import knowledge_visuals as visuals, creative, campaign
        from server.store import DATA
        import xml.etree.ElementTree as ET
        points = ['先看单价与计重方式。','满100元减20元，仅限堂食。','赠品与优惠不可同享。']
        card = dict(headline='满减怎么算？',painPoint='两人用餐能叠加吗？',keyPoints=points)
        for kind in visuals.STORY_FORMATS:
            result = visuals.render_card('artcheck',card,kind,profile={'name':'南街小馆'})
            words = ''
            for page in result.get('pages') or [result]:
                tree = ET.parse(DATA / 'artcheck' / 'knowledge_cards' / (page['id']+'.svg'))
                words += ''.join(tree.getroot().itertext())
            for point in points:
                self.assertIn(point, words, kind)
        plan = creative.prepare("周五双人火锅，满100元减20元，本周五17点至19点，仅限堂食，每桌限一次",
                                dict(name='南街小馆'), [], dict(name='样张', id='sample',method='invite'))
        copy = creative.draft_copy(plan)
        end = campaign.storyboard(plan, copy)[-1]['caption']
        for cue in ('满100元减20元','本周五17点至19点','仅限堂食','每桌限一次'):
            self.assertIn(cue, end)
