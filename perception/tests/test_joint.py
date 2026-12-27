import json
import unittest
from threading import Thread
from concurrent.futures import ThreadPoolExecutor
from urllib.request import Request, build_opener, ProxyHandler
from urllib.parse import urlencode
from urllib.error import HTTPError
from pathlib import Path

from perception.service import build_state, make_server

ROOT=Path(__file__).resolve().parents[2]
DATA=ROOT.parents[1]/"datasets"/"TACK_Tunnel_Data"/"3_img"


class MultiCamera(unittest.TestCase):
    def test_detector_aliases_match(self):
        # Keep legacy paths for standalone V1 clients and the Unity worker.
        from hashlib import sha256
        digest=lambda p:sha256((ROOT/p).read_bytes()).digest()
        self.assertEqual(digest("Detection/best.onnx"),digest("perception/models/crack/best.onnx"))

    def test_streams(self):
        s=build_state({})
        now=[0]
        s.now=lambda:now[0]
        def send(run,cam,t):
            return s.frame(None,dict(run_id=run,camera_id=cam,sample_id=str(t),timestamp_s=t,clock_type="simulation"))
        self.assertTrue(send('a','Front',2))
        self.assertTrue(send('a','Right',2))
        self.assertFalse(send('a','Front',1))
        self.assertTrue(send('b','Front',1))
        self.assertEqual(s.latest('a','Front')['sample_id'],'2')
        self.assertEqual(s.latest('b','Front')['sample_id'],'1')
        self.assertIsNone(s.latest('a','Left')['sample_id'])
        self.assertIsNone(s.latest('a','Front','1')['sample_id'])
        now[0]+=6
        self.assertIsNone(s.latest('a','Front')['sample_id'])
        self.assertTrue(send('a','Front',0))
        for i in range(20):
            send(str(i),'Right',1)
        self.assertEqual(len(s.streams),12)
        self.assertEqual(len(s.lights),12)

    @unittest.skipUnless(DATA.exists(),"local TTD dataset required")
    def test_three_inputs(self):
        s=build_state(dict(profile='v2',stale_s=60))
        server=make_server(s,0)
        t=Thread(target=server.serve_forever,daemon=True)
        t.start()
        url='http://127.0.0.1:'+str(server.server_port)+'/perception/'
        def call(route,query,data=None,expected=200):
            request=Request(url+route+'?'+urlencode(query),data,{'Content-Type':'image/png'})
            try:
                response=build_opener(ProxyHandler({})).open(request,timeout=30)
            except HTTPError as err:
                response=err
            with response:
                self.assertEqual(response.code,expected)
                return response.read()
        names=('Front','Left','Right')
        samples=['TA_Camera3_000147_D_D.png','TB_Camera3_000336_L.png','TA_Camera3_000147_D_A.png']
        def send(i,code=202):
            meta=dict(run_id='audit',camera_id=names[i],sample_id=names[i]+'-1',
                      timestamp_s=1,clock_type='file_relative')
            return call('frame',meta,(DATA/samples[i]).read_bytes(),code)
        try:
            with ThreadPoolExecutor(3) as pool:
                list(pool.map(send,range(3)))
            for i,cam in enumerate(names):
                meta=dict(run_id='audit',camera_id=cam,sample_id=cam+'-1')
                data=json.loads(call('latest',meta))
                for key,value in meta.items():
                    self.assertEqual(data[key],value)
                v={r['type']:r for r in data['results']}
                self.assertEqual(v['water']['status'],'ready')
                self.assertEqual(v['crack']['status'],'ready')
                self.assertEqual(v['water']['metrics']['mask_area_px'],[0,14088,0][i])
                self.assertEqual(sum(b['method']=='v2-strict' for b in v['crack']['metrics']['detections']),int(i==0))
                if i!=2:
                    self.assertTrue(call('overlay',meta).startswith(b'\x89PNG'))
                call('overlay',dict(meta,camera_id=names[(i+1)%3]),expected=404)
                send(i,409)
                print('HTTP_OK',cam,data['sample_id'],v['water']['metrics']['mask_area_px'])
            self.assertEqual(s.joint.calls,3)
        finally:
            server.shutdown()
            server.server_close()
            t.join()
