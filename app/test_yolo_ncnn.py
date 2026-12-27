import unittest
import numpy as np
from yolo_ncnn import prepare_yolo,decode_yolo,decode_raw_yolo


class YoloTests(unittest.TestCase):
    def test_preparation_is_rgb_float_with_correct_padding(self):
        image=np.full((720,1280,3),(10,20,200),np.uint8)
        tensor,layout=prepare_yolo(image)
        self.assertEqual(tensor.shape,(3,416,416))
        np.testing.assert_allclose(tensor[:,200,200],np.array([200,20,10])/255,rtol=1e-6)
        np.testing.assert_allclose(tensor[:,0,0],np.array([114]*3)/255,rtol=1e-6)
        self.assertEqual(layout,(.325,0,91,1280,720))

    def test_decoded_output_counts_person_and_suppresses_duplicate(self):
        rows=np.zeros((3,84),np.float32)
        rows[:,:4]=[[208,208,100,200],[209,209,100,200],[50,50,20,20]]
        rows[0,4]=.9;rows[1,4]=.8;rows[2,5]=.95
        detections=decode_yolo(rows,(1,0,0,416,416))
        self.assertEqual(len(detections),1)
        self.assertAlmostEqual(detections[0]['confidence'],.9,places=5)
        other=decode_yolo(rows.T,(1,0,0,416,416))
        self.assertEqual(detections,other)

    def test_unexpected_unprocessed_head_is_rejected(self):
        with self.assertRaises(ValueError):decode_yolo(np.zeros((3549,144)),(1,0,0,416,416))

    def test_maintainer_rectangle_padding_and_raw_dfl(self):
        tensor,_=prepare_yolo(np.zeros((720,1280,3),np.uint8),416,rect=True)
        self.assertEqual(tensor.shape,(3,256,416))
        rows=np.full((21,144),-20.,np.float32)
        rows[5,64]=np.log(9)
        rows[5,:64].reshape(4,16)[:,2]=20
        detections=decode_raw_yolo(rows,(1,0,0,32,32),(32,32))
        self.assertEqual(len(detections),1)
        self.assertAlmostEqual(detections[0]['confidence'],.9,places=5)
        np.testing.assert_allclose(detections[0]['box'],[0,0,.875,.875],atol=.001)


if __name__=='__main__':unittest.main()
