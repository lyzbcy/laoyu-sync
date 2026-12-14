import bootstrap
import sys
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'core'))
import runtime_policy as runtime
from workarea import fit
from pet import pet_scale


class RuntimeTests(TestCase):
    def test_20_displays(self):
        for width, height in [(1366,768), (1920,1080), (2560,1440), (3840,2160)]:
            for scale in [1, 1.25, 1.5, 1.75, 2]:
                for area in [(0,0,width,height-48),(-width+48, -120, 0, height-120)]:
                    l,t,r,b = area
                    for w,h in [(1180,780),(460,300),(2210,1270)]:
                        for point in [None, (-4000,3100),(800,-600)]:
                            x,y,dw,dh=fit(area,(int(w*scale),int(h*scale)),point)
                            self.assertTrue(x>=l and y>=t and x+dw<=r and y+dh<=b)
                    ratio=pet_scale(area,96*scale)
                    self.assertEqual(ratio,scale)
                    self.assertTrue(160*ratio<=r-l and 154*ratio<=b-t)

    def test_cpu(self):
        self.assertEqual(runtime.pressure((10,20),(20,120)),90)
        self.assertIsNone(runtime.pressure((10,20),(10,20)))

    def test_safe_start(self):
        with patch.object(runtime,'login_command',return_value=''):
            self.assertFalse(runtime.login_enabled())
            with self.assertRaises(ValueError):
                runtime.set_login(True)

    def test_auto_repair_backoff_and_opt_out(self):
        policy=runtime.Policy()
        mgr=Mock()
        mgr.status.return_value={'folders':[{'pullErrors':1}], 'syncthing':{'api_ok':True}}
        settings=dict(auto_repair=True,optimize=True)
        with patch.object(runtime.config,'get',side_effect=settings.get), \
                patch.object(runtime,'sample',side_effect=[90,70,50,50,50,50]), \
                patch.object(runtime.sync_repair,'run',return_value={'actions':[]}) as repair:
            policy.tick(mgr,1)
            policy.tick(mgr,6)
            self.assertTrue(policy.state['high'])
            mgr.status.assert_not_called()
            policy.tick(mgr,11)
            policy.tick(mgr,16)
            repair.assert_called_once_with(mgr,repair=True)
            policy.tick(mgr,101)
            self.assertEqual(policy.next_check,281)
            settings['auto_repair']=False
            policy.tick(mgr,500)
            self.assertEqual(repair.call_count,2)
