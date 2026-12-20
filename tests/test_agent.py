import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import unittest, agent, json
from unittest.mock import patch
from io import BytesIO

class Agent(unittest.TestCase):
    def test_timeline(self):
        ms=agent.demo()
        for i,v in [(61,None),(77,.85),(91,.83),(420,.83)]:
            a=agent.analyze(dict(messages=ms[:i]))
            if v:
                self.assertEqual(a['spec']['series'][0][1],[.81,v])
                self.assertEqual(a['spec']['refs'],[29,61,77 if i==77 else 91])
            else:
                self.assertIsNone(a['spec'])
        self.assertNotIn('0.85',str(a['spec']))
        self.assertNotIn('0.93',str(a['spec']))

    def test_shapes(self):
        self.assertIsNone(agent.analyze(dict(messages=agent.demo(),query='比较各组耗时'))['spec'])
        for bad in ['模型=3','A=1% B=2','a: 1,2\nb: 3,4,5','请画一下']:
            self.assertIsNone(agent.parse_chart(bad,1))
        self.assertEqual(agent.parse_chart('A=1% B=2%',3)['refs'],[3])
        self.assertEqual(agent.parse_chart('甲 → 乙 → 丙',4)['kind'],'flow')
        self.assertEqual(agent.parse_chart('loss: 3,2,1',5)['kind'],'line')

    def test_isolation(self):
        result=agent.analyze(dict(messages=[{'role':'user','text':'项目目标是写诗。'}]))
        self.assertEqual([f['text'] for f in result['facts']],['写诗'])
        self.assertIsNone(result['spec'])

    def test_vision_mock(self):
        body={'choices':[{'message':{'content':'{"answer":"标签重叠","fix":"wide"}'}}]}
        with patch.object(agent,'KEY','test'), patch.object(agent,'MODEL','test'),patch.object(
            agent.urllib.request,'urlopen',return_value=BytesIO(json.dumps(body).encode())) as mock:
            out=agent.model({'context':{},'image':'data:image/png;base64,AA=='})
            self.assertEqual(out['fix'],'wide')
            sent=json.loads(mock.call_args.args[0].data)
            self.assertEqual(sent['messages'][1]['content'][1]['type'],'image_url')

    def test_sjtu_routes(self):
        body={'choices':[{'message':{'content':'{"answer":"ok"}'}}]}
        with patch.multiple(agent,BASE='https://models.sjtu.edu.cn/api/v1',KEY='mock',MODEL='deepseek-chat',VISION='qwen',_calls=[]),patch.object(
            agent.urllib.request,'urlopen',side_effect=lambda *a,**kw:BytesIO(json.dumps(body).encode())) as mock:
            for j in range(10):
                agent.model(dict(context={},image='data:image/png;base64,AA==' if j%2 else None))
                sent=json.loads(mock.call_args.args[0].data)
                self.assertEqual(sent['model'],'qwen' if j%2 else 'deepseek-chat')
            with self.assertRaises(ValueError):
                agent.model(dict(context={}))
            self.assertEqual(mock.call_count,10)

if __name__=='__main__':
    unittest.main()
