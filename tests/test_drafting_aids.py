"""Run from the repository root with python -m unittest discover -s tests."""
import math
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'/'airport_canvas'))
from PySide6 import QtWidgets as W, QtCore as C
from PySide6.QtTest import QTest
import drafting_aids as aids
from shortcuts21 import normalize


class DirectionTests(unittest.TestCase):
    def test_existing_binding_wins(self):
        self.assertEqual(normalize({'save':'R'})['rulers'],'')
        self.assertEqual(normalize({'save':'P'})['reference_direction'],'')

    def test_ruler_spacing(self):
        for zoom in (.02,.05,.5,1,2,7,20,50,200):
            pitch=aids.graduation(zoom)*zoom
            self.assertTrue(89.99<=pitch<=225.01)

    def test_reference(self):
        asset=dict(kind='APRON',props={},points=[[0,0],[80,0],[80,90]])
        app=SimpleNamespace(scene=SimpleNamespace(assets={'a':asset}),zoom=4,
                            can_edit_object=lambda oid:True,sketch_active=False,
                            active_special_view=lambda:None,render_items=[])
        u=aids.reference(app,[40,45])[3]
        self.assertAlmostEqual(u[0]/u[1],80/90)
        asset.update(kind='RUNWAY',points=[[0,0],[80,0]],props={'width':30})
        self.assertEqual(aids.reference(app,[80,7])[3],(0,1))
        self.assertEqual(aids.reference(app,[40,14])[3],(1,0))
        asset.update(kind='TAXIWAY')
        app.render_items=[dict(taxi_edge11=True,oid='a',points=[[10,15],[30,25]])]
        u=aids.reference(app,[20,20])[3]
        self.assertAlmostEqual(u[1]/u[0],.5)
        app.can_edit_object=lambda oid:False
        self.assertIsNone(aids.reference(app,[20,20]))
        self.assertIsNone(aids.reference(app,[30,0]))

    def test_parallel_offset_does_not_pull_endpoint_sideways(self):
        path=dict(kind='ROAD',props={'width':7},points=[[0,0],[80,0]])
        app=SimpleNamespace(scene=SimpleNamespace(assets={'a':path}),zoom=2,
                            mode='ROAD',can_edit_object=lambda oid:True)
        with patch('roads10.hit',return_value=(2,'a',30,[30,0])):
            self.assertIsNone(aids.aligned_snap(app,[30,2],(1,0)))
            self.assertEqual(aids.aligned_snap(app,[30,2],(0,1))[3],[30,0])


class WindowTests(unittest.TestCase):
    def test_canvas(self):
        import user_settings34 as prefs
        from qt_app21 import AirportApp
        from airport_scene import AirportScene
        app=W.QApplication.instance() or W.QApplication([])
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        config=Path(tmp.name)/'test.aci'
        config.write_text('[display]\ngpu_viewport=false\ndark_mode24=false\n',encoding='utf8')
        for p in [patch.object(prefs,'path',lambda:config),patch.object(prefs,'migrate',lambda *_:None)]+[
                patch.object(AirportApp,name,lambda *args:None) for name in
                ('publish_recovery','recovery_heartbeat','clear_recovery','autosave_project',
                 'offer_recovery','remember_current_project')]:
            p.start()
            self.addCleanup(p.stop)
        a=AirportApp(AirportScene())
        self.addCleanup(a.q.deleteLater)
        self.addCleanup(a.q.hide)
        a.q.showNormal()
        a.q.resize(1550,940)
        def settle():
            for _ in range(6):app.processEvents()
        settle()
        v=a.canvas.q.viewport()
        def key(k,mod=C.Qt.NoModifier):
            QTest.keyClick(v,k,mod);settle()
        def click(x,y,mod=C.Qt.NoModifier):
            QTest.mouseClick(v,C.Qt.LeftButton,mod,C.QPoint(x,y));settle()
        def move(x,y):
            QTest.mouseMove(v,C.QPoint(x,y));settle()

        v.setFocus()
        a.zoom=2;a.origin=[300,350];a.redraw();settle()
        key(C.Qt.Key_R)
        assert a.drafting.ruler.isChecked()
        a.set_mode("RUNWAY");click(200,200);click(600,400)
        assert len(a.scene.assets)==1
        a.set_mode("TAXIWAY")
        key(C.Qt.Key_P);assert a.drafting.picking
        click(400,300)
        assert a.drafting.ref and not a.points
        click(280,480);move(518,550)
        click(518,550)
        def angle(x,y):
            p,q=a.points[-2:]
            assert abs((q[0]-p[0])*y-(q[1]-p[1])*x)<1e-5
        angle(2,-1)
        click(704,578,C.Qt.ControlModifier);angle(1,0)
        click(790,420);angle(1,2)
        move(772,520)
        QTest.keyPress(v,C.Qt.Key_Control);settle()
        assert a.drafting.guide[2] in ('水平','铅垂')
        QTest.keyRelease(v,C.Qt.Key_Control);settle()
        assert a.drafting.guide[2] in ('平行','垂直')
        key(C.Qt.Key_P)
        assert a.drafting.picking and a.drafting.ref
        key(C.Qt.Key_Escape)
        assert not a.drafting.picking and not a.drafting.ref and a.points
        key(C.Qt.Key_R);assert not a.drafting.ruler.isChecked()
        key(C.Qt.Key_Escape)
        assert a.mode=='SELECT'
        a.set_mode('APRON')
        click(310,210);click(500,235,C.Qt.ControlModifier);angle(1,0)
        click(510,440,C.Qt.ControlModifier);angle(0,1)
        click(450,500,C.Qt.ShiftModifier);angle(1,1)
        key(C.Qt.Key_P);click(420,310)
        assert a.drafting.ref
        a.drafting.group.actions()[1].trigger()
        click(650,290);angle(2,-1)
        a.drafting.group.actions()[2].trigger()
        click(760,405);angle(1,2)
        key(C.Qt.Key_Escape);key(C.Qt.Key_Escape)
        a.set_mode('TAXIWAY')
        click(300,430);click(302,246,C.Qt.ControlModifier);angle(0,1)
        assert math.dist(a.points[-1],[0,50])<1e-6
        key(C.Qt.Key_Escape)
        a.set_mode('ROAD');click(320,380);click(520,359,C.Qt.ControlModifier);angle(1,0)
        key(C.Qt.Key_Escape)
        a.view_tools21_2.angle(.53)
        a.set_mode('APRON');click(410,330);click(480,370,C.Qt.ControlModifier);angle(1,0)
        key(C.Qt.Key_Escape)
        key(C.Qt.Key_F9);assert a.sketch_active
        key(C.Qt.Key_R);assert a.drafting.ruler.isChecked()
        a.set_mode('TAXIWAY');click(530,525);click(618,540,C.Qt.ControlModifier)
        assert len(a.points)==2
        key(C.Qt.Key_Escape)
        key(C.Qt.Key_F9)
        from shortcuts21 import normalize
        assert normalize({'save':'R'})['rulers']==''
        key(C.Qt.Key_F7);assert a.lighting_view.active
        key(C.Qt.Key_R);assert not a.drafting.ruler.isChecked()
        key(C.Qt.Key_F7);key(C.Qt.Key_F8);assert a.chart_view.active
        key(C.Qt.Key_R);assert a.drafting.ruler.isChecked()
        key(C.Qt.Key_F8)
        entry=W.QLineEdit(a.q)
        entry.show();entry.setFocus();settle()
        QTest.keyClicks(entry,'rp')
        assert entry.text()=='rp' and not a.drafting.picking and a.drafting.ruler.isChecked()
        

