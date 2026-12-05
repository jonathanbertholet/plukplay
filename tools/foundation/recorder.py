"""Run the pinned Generaloid recorder with Station VP8 camera support."""

import io
import signal
import sys
from pathlib import Path

import av

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'vendor/generaloid'))
from recorder import live, server  # noqa: E402


class StationCapture(live.LiveCapture):
    def __init__(self, host):
        super().__init__(host=host)
        self.decoders = {}

    def _on_cam(self, camera, entry, mono, wall):
        envelope = live.usbvideo.RxEnvelopeReader(memoryview(bytes(entry.Data)))
        if envelope.get_type() != live.usbvideo.RxEnvelopeType.ET_FRAMES:
            self.decoders.pop(camera, None)
            return super()._on_cam(camera, entry, mono, wall)
        packet = envelope.get_frames()
        if packet is None:
            return
        format_info = packet.get_format()
        if format_info.get_kind() != live.fr.FrameFormatKind.FF_VP8:
            self.decoders.pop(camera, None)
            return super()._on_cam(camera, entry, mono, wall)
        state = self.cams.get(camera)
        if state is None:
            return
        if packet.get_keyframe():
            decoder = av.CodecContext.create('vp8', 'r')
            self.decoders[camera] = (bytes(entry.ID.ID), decoder)
        else:
            chain = self.decoders.get(camera)
            if chain is None or bytes(packet.get_keyframe_ptr()) != chain[0]:
                self.decoders.pop(camera, None)
                return
            _, decoder = chain
        frames = packet.get_frames_data() or []
        stamps = packet.get_stamps() or []
        for index, data in enumerate(frames):
            try:
                pictures = decoder.decode(av.Packet(bytes(data)))
            except av.FFmpegError as error:
                self.decoders.pop(camera, None)
                self._error(f'usbvideo/{camera}', error)
                return
            if pictures:
                stamp = stamps[index] if index < len(stamps) else None
                self._write_picture(camera, state, pictures[-1], stamp, mono, wall)

    def _write_picture(self, camera, state, picture, stamp, mono, wall):
        output = io.BytesIO()
        picture.to_image().save(output, 'JPEG', quality=85)
        jpeg = output.getvalue()
        info = {'station_ns': stamp.get_local_stamp_ns() if stamp else None,
                'station_mono_ns': stamp.get_monotonic_stamp_ns() if stamp else None,
                'index': stamp.get_index() if stamp else None,
                'w': picture.width, 'h': picture.height}
        with self.lock:
            state.update(jpeg=jpeg, mono=mono, wall=wall, info=info, w=picture.width, h=picture.height)
            state['frames'] += 1
            state['times'].append(mono)
            writer = self.writer
        if writer:
            writer.frame(camera, jpeg, mono, wall, info)
        if state['stalled']:
            state['stalled'] = False
            self._event('camera_live', cam=camera[:8], role=state['role'], w=picture.width, h=picture.height)


def serve():
    def shutdown(_signum, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, shutdown)
    capture = StationCapture('127.0.0.1:19888').start()
    service = server.Service(capture=capture)
    httpd = server.make_server(service, '127.0.0.1', 18900)
    print('Station recorder at http://127.0.0.1:18900 (JPEG and VP8)', flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if service.active:
            service.stop(service.active.id)
        httpd.server_close()


if __name__ == '__main__':
    serve()
