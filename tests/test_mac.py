import sys
import unittest
from unittest.mock import Mock, patch


@unittest.skipUnless(sys.platform == 'darwin', 'macOS only')
class Audio(unittest.TestCase):
    def setUp(self):
        try:
            import mac_audio
        except ImportError as exc:
            self.skipTest(str(exc))
        self.mac = mac_audio

    def test_denial_does_not_record(self):
        w = Mock()
        mic = self.mac.Capture(w)
        with patch.object(self.mac,'QCoreApplication') as core:
            app = core.instance.return_value
            app.checkPermission.return_value = self.mac.Qt.PermissionStatus.Denied
            mic.begin()
            app.requestPermission.assert_not_called()
            w.begin_recording.assert_not_called()
            self.assertIsNone(mic.source)

    def test_ready_read_and_close(self):
        w = Mock()
        mic = self.mac.Capture(w)
        mic.source, mic.stream = Mock(),Mock()
        source = mic.source
        mic.stream.readAll.return_value = b'\x08\x00'
        mic.read()
        w.consume.assert_called_once_with(b'\x08\x00')
        mic.end()
        mic.end()
        source.stop.assert_called_once()
        self.assertIsNone(mic.stream)

    def test_abort_disconnected_stream_then_record_again(self):
        for before_restart in (True, False):
            with self.subTest(before_restart=before_restart):
                self.check_disconnect(cancel=True, before_restart=before_restart)

    def test_abort_active_stream(self):
        self.check_disconnect(cancel=True, active=True)

    def test_stop_disconnected_stream_then_record_again(self):
        self.check_disconnect(cancel=False)

    def test_ready_read_before_disconnect_cleanup(self):
        self.check_disconnect(cancel=None)

    def test_short_disconnect(self):
        self.check_disconnect(cancel=None, size=3198)

    def make_window(self):
        import standalone
        mac = self.mac

        class HeadlessWidget:
            def __init_subclass__(cls):
                cls.__init__ = lambda self: None

        with patch('PyQt6.QtWidgets.QWidget', HeadlessWidget), \
                patch('PyQt6.QtWidgets.QApplication'), \
                patch.object(HeadlessWidget, 'show', create=True), \
                patch.dict('os.environ', REMARK_UI_CHECK='0'):
            windows = []
            standalone.desktop(lambda app, win, timer: windows.append(win))
        w = windows[0]
        w.record, w.source, w.refresh, w.cancel = Mock(), Mock(), Mock(), Mock()
        w.overlay, w.level, w.status, w.decode = Mock(), Mock(), Mock(), Mock()
        w.hold = None
        w.buffer = bytearray()
        w.cancel.isEnabled.side_effect = lambda: w.cancel.setEnabled.call_args.args[0]
        mic = w.mic = mac.Capture(w)
        return w

    def test_stopped_during_start_then_retry(self):
        mac = self.mac
        stopped = mac.QAudio.State.StoppedState
        for emit in (False, True):
            with self.subTest(emit=emit), patch.object(mac, 'QCoreApplication') as core, \
                    patch.object(mac, 'QMediaDevices') as devices, \
                    patch.object(mac, 'QAudioSource') as audio, patch.object(mac, 'QTimer') as timer:
                w = self.make_window()
                w.begin_recording = Mock(wraps=w.begin_recording)
                w.source.currentData.return_value = None
                core.instance.return_value.checkPermission.return_value = mac.Qt.PermissionStatus.Granted
                devices.defaultAudioInput.return_value.isNull.return_value = False
                old, new = Mock(), Mock()
                audio.side_effect = [old, new]
                for source in (old, new):
                    source.error.return_value = mac.QAudio.Error.NoError
                    source.state.return_value = mac.QAudio.State.ActiveState

                def stop_at_subscription(callback):
                    old.state.return_value = stopped
                    if emit:
                        callback(stopped)

                old.stateChanged.connect.side_effect = stop_at_subscription
                w.mic.begin()
                w.begin_recording.assert_not_called()
                old.stop.assert_called_once()
                old.deleteLater.assert_called_once()
                self.assertIsNone(w.mic.source)
                self.assertIsNone(w.mic.stream)
                w.status.setText.assert_called_with('Нет доступа к микрофону или устройство отключено')
                w.record.setEnabled.assert_called_with(True)
                self.assertFalse(w.cancel.isEnabled())

                w.mic.begin()
                w.begin_recording.assert_called_once_with()
                if emit:
                    timer.singleShot.call_args.args[1]()
                self.assertIs(w.mic.source, new)
                self.assertTrue(w.cancel.isEnabled())
                old.start.return_value.readyRead.connect.call_args.args[0]()
                old.start.return_value.readAll.assert_not_called()
                new.start.return_value.readAll.assert_not_called()
                self.assertEqual(w.buffer, b'')
                new.start.return_value.readAll.return_value = b'b' * 3200
                new.start.return_value.readyRead.connect.call_args.args[0]()
                self.assertEqual(w.buffer, b'b' * 3200)
                w.mic.end()

    def test_abort_pending_permission_then_restart(self):
        mac = self.mac
        status = mac.Qt.PermissionStatus
        for outcome in ('ready', 'denied', 'missing'):
            with self.subTest(outcome=outcome), patch.object(mac, 'QCoreApplication') as core, \
                    patch.object(mac, 'QMediaDevices') as devices, patch.object(mac, 'QAudioSource') as audio:
                w = self.make_window()
                w.discard = True
                w.cancel.setEnabled(False)
                w.source.currentData.return_value = None
                app = core.instance.return_value
                app.checkPermission.return_value = status.Undetermined
                devices.defaultAudioInput.return_value.isNull.return_value = outcome == 'missing'
                audio.return_value.error.return_value = mac.QAudio.Error.NoError

                w.mic.begin()
                first = app.requestPermission.call_args.args[1]
                w.abort()
                w.record.setEnabled.assert_called_with(True)
                self.assertFalse(w.cancel.isEnabled())

                w.mic.begin()
                second = app.requestPermission.call_args.args[1]
                app.checkPermission.return_value = status.Granted
                first(w.mic.permission)
                audio.assert_not_called()
                w.record.setEnabled.assert_called_with(False)
                self.assertTrue(w.cancel.isEnabled())

                if outcome == 'denied':
                    app.checkPermission.return_value = status.Denied
                second(w.mic.permission)
                w.record.setEnabled.assert_called_with(True)
                self.assertIsNone(w.mic.pending)
                if outcome == 'ready':
                    audio.return_value.start.assert_called_once_with()
                    w.overlay.start.assert_called_once_with()
                    self.assertTrue(w.cancel.isEnabled())
                else:
                    audio.assert_not_called()
                    self.assertFalse(w.cancel.isEnabled())

    def test_close_pending_permission_then_restart(self):
        self.check_close_pending_permission_then_restart(cancel=False)

    def test_close_pending_permission_then_restart_and_cancel(self):
        self.check_close_pending_permission_then_restart(cancel=True)

    def check_close_pending_permission_then_restart(self, cancel):
        from PyQt6.QtWidgets import QApplication
        from PyQt6.QtGui import QCloseEvent
        from PyQt6.QtCore import QProcess, QTimer

        app = QApplication.instance() or QApplication([])
        w = self.make_window()
        w.install = Mock()
        w.install.state.return_value = QProcess.ProcessState.NotRunning
        w.decode.isRunning.return_value = False
        w.rec = QProcess()
        w.source.currentData.return_value = None
        mic = w.mic
        mac = self.mac
        replies = []
        with patch.object(app, 'checkPermission') as check, \
                patch.object(app, 'requestPermission', side_effect=lambda _, cb: replies.append(cb)), \
                patch.object(mac, 'QMediaDevices') as devices, \
                patch.object(mac, 'QAudioSource') as audio:
            devices.defaultAudioInput.return_value.isNull.return_value = False
            source = audio.return_value
            source.error.return_value = mac.QAudio.Error.NoError
            source.start.return_value.readAll.return_value = b'b' * 3200

            def grant(callback):
                check.return_value = mac.Qt.PermissionStatus.Granted
                QTimer.singleShot(0, lambda: callback(mic.permission))
                app.processEvents()

            for overlap in (False, True):
                check.return_value = mac.Qt.PermissionStatus.Undetermined
                mic.begin()
                event = QCloseEvent()
                event.ignore()
                w.closeEvent(event)
                self.assertTrue(event.isAccepted())
                w.record.setEnabled.assert_called_with(True)
                self.assertFalse(w.cancel.isEnabled())
                if overlap:
                    mic.begin()
                grant(replies.pop(0))
                source.start.assert_not_called()
                w.record.setEnabled.assert_called_with(not overlap)

            grant(replies.pop())
            source.start.assert_called_once()
            if cancel:
                w.abort()
                source.stop.assert_called_once()
                self.assertFalse(w.cancel.isEnabled())
                w.decode.start.assert_not_called()
                return
            w.stop()
            self.assertEqual(w.decode.raw, b'b' * 3200)
            w.decode.start.assert_called_once()

    def test_queued_stop_after_restart(self):
        from PyQt6.QtCore import QTimer
        from PyQt6.QtWidgets import QApplication

        app = QApplication.instance() or QApplication([])
        mac = self.mac
        w = self.make_window()
        mic = w.mic
        old, new, retry = Mock(), Mock(), Mock()
        for source in (old, new, retry):
            source.error.return_value = mac.QAudio.Error.NoError
            source.state.return_value = mac.QAudio.State.ActiveState
        w.source.currentData.return_value = None
        stopped = mac.QAudio.State.StoppedState
        with patch.object(mac, 'QCoreApplication') as core, \
                patch.object(mac, 'QMediaDevices') as devices, \
                patch.object(mac, 'QAudioSource', side_effect=[old, new, retry]), \
                patch.object(mic, 'failed', wraps=mic.failed) as failed:
            core.instance.return_value.checkPermission.return_value = mac.Qt.PermissionStatus.Granted
            devices.defaultAudioInput.return_value.isNull.return_value = False
            mic.begin()
            callback = old.stateChanged.connect.call_args.args[0]
            events = []

            def deliver():
                events.append(mic.source)
                callback(stopped)
                QTimer.singleShot(0, lambda: events.append('drained'))

            QTimer.singleShot(0, deliver)
            w.abort()
            mic.begin()
            data = b'bc' * 1600
            w.consume(data)
            app.processEvents()
            app.processEvents()
            self.assertEqual(events, [new, 'drained'])
            self.assertEqual(w.buffer, data)
            self.assertIs(mic.source, new)
            failed.assert_not_called()
            new.start.return_value.readAll.return_value = b'de'
            w.stop()
            self.assertEqual(w.decode.raw, data + b'de')
            w.decode.start.assert_called_once()

            mic.begin()
            retry.state.return_value = stopped
            notify = retry.stateChanged.connect.call_args.args[0]
            notify(stopped)
            notify(stopped)
            app.processEvents()
            retry.stop.assert_called_once_with()
            w.status.setText.assert_called_with('Нет сигнала, проверь микрофон')

    def check_disconnect(self, cancel, before_restart=False, active=False, size=3200):
        mac = self.mac
        w = self.make_window()
        mic = w.mic
        old, new = Mock(), Mock()
        for source in (old, new):
            source.error.return_value = mac.QAudio.Error.NoError
        w.source.currentData.return_value = None
        with patch.object(mac, 'QCoreApplication') as core, \
                patch.object(mac, 'QMediaDevices') as devices, \
                patch.object(mac, 'QAudioSource', side_effect=[old, new]), \
                patch.object(mac, 'QTimer') as timer:
            core.instance.return_value.checkPermission.return_value = mac.Qt.PermissionStatus.Granted
            devices.defaultAudioInput.return_value.isNull.return_value = False
            mic.begin()
            w.hold = Mock(active=True)
            w.hold.clear.side_effect = lambda: setattr(w.hold, 'active', False)
            w.result = Mock()
            w.result.document.return_value.isModified.return_value = False
            pcm = b'a' * size
            w.consume(pcm)
            self.assertTrue(w.cancel.isEnabled())
            if active:
                old.state.return_value = mac.QAudio.State.ActiveState
                self.assertIsNone(mic.pending)
                self.assertEqual(w.buffer, pcm)
                finish = mic.finish

                def check_finish():
                    self.assertEqual(len(w.buffer), 0)
                    finish()

                with patch.object(mic, 'finish', check_finish):
                    w.abort()
                w.status.setText.assert_called_with('Запись отменена')
                self.assertEqual(w.buffer, b'')
                w.decode.start.assert_not_called()
                return
            old.state.return_value = mac.QAudio.State.StoppedState
            old.stateChanged.connect.call_args.args[0](mac.QAudio.State.StoppedState)
            delayed = timer.singleShot.call_args.args[1]
            stream = old.start.return_value
            stream.readAll.side_effect = RuntimeError('disconnected')
            if cancel is None:
                stream.readyRead.connect.call_args.args[0]()
                delayed()
            elif cancel:
                w.abort()
                if before_restart:
                    delayed()
                w.status.setText.assert_called_with('Запись отменена')
            else:
                w.stop()
            saved = not cancel and size >= 3200
            if saved:
                w.decode.start.assert_called_once_with()
                self.assertEqual(w.decode.raw, pcm)
                self.assertFalse(w.hold.active)
                w.display('Тест', True)
                w.result.insertPlainText.assert_called_once_with('Тест')
                w.hold.deliver.assert_not_called()
                w.decode.start.reset_mock()
                w.record.setEnabled(True)
            w.record.setText.assert_called_with('Запись')
            w.record.setEnabled.assert_called_with(True)
            stream.readAll.assert_not_called()
            self.assertIsNone(mic.source)
            self.assertIsNone(mic.stream)
            old.stop.assert_called_once()
            old.deleteLater.assert_called_once()
            self.assertEqual(w.buffer, b'')
            w.decode.start.assert_not_called()

            new.state.return_value = mac.QAudio.State.ActiveState
            mic.begin()
            fresh = new.start.return_value
            fresh.readAll.side_effect = [b'b' * 3200, b'cc']
            fresh.readyRead.connect.call_args.args[0]()
            if cancel is not None and not before_restart:
                delayed()
            w.status.setText.assert_called_with('Идёт запись')
            self.assertIs(mic.source, new)
            self.assertIs(mic.stream, fresh)
            w.stop()
            self.assertEqual(w.decode.raw, b'b' * 3200 + b'cc')
            w.decode.start.assert_called_once()

    def test_conflict_cancels_pending_capture(self):
        from mac_hold import Hold
        hold = Hold.__new__(Hold)
        hold.lib = Mock()
        hold.win = Mock()
        hold.combo = Mock()
        hold.timer = Mock()
        hold.combo.currentData.return_value = 0
        hold.combo.setCurrentIndex.side_effect = lambda _: hold.change()
        hold.lib.remark_status.return_value = -1
        hold.active = True
        hold.poll()
        self.assertFalse(hold.active)
        hold.win.abort.assert_called_once()
        hold.lib.remark_insert.assert_not_called()
