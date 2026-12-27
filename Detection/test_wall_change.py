"""Regression checks using only captured images and the clean reference library."""
import unittest
from wall_change import REF,WallReference,read_image

class TestReference(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.models={c:WallReference(c) for c in (1,2)}

    def test_clean(self):
        for model in self.models.values():
            for f in model.frames:
                self.assertEqual(model.detect(f),[])

    def test_unknown_view(self):
        for model in self.models.values():
            self.assertIsNone(model.detect(model.frames[0]*0))

    def test_side_views(self):
        # Calibration probe, separate from the 82631 evaluation run.
        folder=REF.parent/'验证记录'/'Random30-73127-12'/'probe'
        for camera,i,label in [(1,60,'crack'),(1,75,'seepage'),(2,61,'crack'),(2,41,'seepage')]:
            image=read_image(folder/f'30-{camera}-{i}.png')
            boxes=self.models[camera].detect(image)
            self.assertTrue(any(b['label']==label and abs(b['x']+b['w']/2-480)<=56 for b in boxes))

if __name__=='__main__':
    unittest.main()
