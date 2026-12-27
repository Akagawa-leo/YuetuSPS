import unittest
from unittest.mock import patch
import numpy as np
from types import SimpleNamespace
import yolo_worker as worker
from ttd_side import SideModel


class MonthTests(unittest.TestCase):
    def test_hairline(self):
        model=SideModel.__new__(SideModel)
        model.model=model.rules=None
        def count(dx=0,gap=43,width=1):
            a=dict(label="crack",x=70,y=60,w=width,h=4,score=.9,area=4)
            items=[a,dict(a,x=70+dx,y=64+gap)]
            with patch("ttd_side.predict",return_value=items):
                return len(list(model.detect(np.zeros((256,256,3),np.uint8))))
        self.assertEqual(count(),1)
        self.assertEqual(count(dx=4),2)
        self.assertEqual(count(gap=49),2)
        self.assertEqual(count(width=8),2)

    def test_exact_cache(self):
        a,b=SimpleNamespace(memo={}),SimpleNamespace(memo={})
        data=bytearray(worker.SIZE)
        with patch.object(worker,'boxes_from_yolo',return_value=[]) as predict:
            self.assertFalse(worker.detect(a,0,data,frame=1)['cached'])
            r=worker.detect(a,0,data,frame=2)
            self.assertTrue(r['cached'])
            self.assertEqual(r['sample'],'Front-2')
            self.assertFalse(worker.detect(b,0,data,frame=2)['cached'])
            data[1]=1
            self.assertFalse(worker.detect(a,0,data,frame=3)['cached'])
            self.assertEqual(predict.call_count,3)


if __name__=='__main__':
    unittest.main()
