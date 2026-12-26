"""Resolve MP4 fallback: file safety, cancellation and optional real encodes."""

import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from winharbor import resolve_export
from winharbor.common import Problem


class ResolveExport(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "映像 ; $ & ' 01.MOV"
        self.source.write_bytes(b"input")
        self.cancel = threading.Event()

    def convert(self):
        return resolve_export.convert(self.source, self.cancel, lambda _: None)

    def test_no_replace_even_for_dangling_symlinks(self):
        target = self.source.with_suffix(".mp4")
        target.write_bytes(b"previous")
        link = self.root / f"{self.source.stem} (2).mp4"
        link.symlink_to(self.root / "missing")
        stage = self.root / "staged.mp4"
        stage.write_bytes(b"complete")
        self.assertEqual(resolve_export._publish(stage, self.source).name,
                         f"{self.source.stem} (3).mp4")
        self.assertEqual(self.source.read_bytes(), b"input")
        self.assertTrue(link.is_symlink())
        self.assertFalse(link.exists())
        self.assertEqual(target.read_bytes(), b"previous")

    def test_publish_on_a_drive_without_hard_links(self):
        stage = self.root / "staged.mp4"
        stage.write_bytes(b"complete")
        with patch.object(os, "link", side_effect=PermissionError):
            result = resolve_export._publish(stage, self.source)
        self.assertEqual(result.read_bytes(), b"complete")
        self.assertFalse(stage.exists())

    def test_cancel_before_worker_starts(self):
        self.cancel.set()
        with patch.object(shutil, "which") as lookup:
            self.assertIsNone(self.convert())
            lookup.assert_not_called()

    def test_ffmpeg_absent(self):
        with patch.object(shutil, "which", return_value=None), self.assertRaisesRegex(Problem, "FFmpeg"):
            self.convert()

    def test_bad_inputs_never_start_encoder(self):
        self.source.unlink()
        directory = self.root / "folder.mov"
        directory.mkdir()
        link = self.root / "link.mov"
        link.symlink_to(directory)
        empty = self.root / "empty.mov"
        empty.touch()
        fifo = self.root / "fifo.mov"
        os.mkfifo(fifo)
        with patch.object(shutil, "which", return_value="/usr/bin/ffmpeg"), patch.object(subprocess, "Popen") as run:
            for path in (self.source, directory, link, empty, fifo, "https://example.invalid/input.mov"):
                with self.subTest(path=path), self.assertRaises(Problem):
                    resolve_export.convert(path, self.cancel, lambda _: None)
            run.assert_not_called()

    def test_changed_input_and_cancel_discard_staging_file(self):
        def changed(command, fd, stage, *_):
            stage.write_bytes(b"partial")
            self.source.write_bytes(b"later export")
        with patch.object(shutil, "which", return_value="/usr/bin/ffmpeg"):
            with patch.object(resolve_export, "_encode", changed), self.assertRaisesRegex(Problem, "変更"):
                self.convert()
            with patch.object(subprocess, "Popen") as run:
                proc = run.return_value.__enter__.return_value
                proc.poll.return_value = None
                proc.returncode = -9
                run.side_effect = lambda *args, **kwargs: self.cancel.set() or run.return_value
                self.assertIsNone(self.convert())
                proc.kill.assert_called_once()
        self.assertEqual(list(self.root.iterdir()), [self.source])

    @unittest.skipUnless(shutil.which("ffmpeg", path=os.defpath) and shutil.which("ffprobe", path=os.defpath),
                         "requires the optional system FFmpeg tools")
    def test_real_mov_to_mp4_with_and_without_audio(self):
        with self.assertRaises(Problem):
            self.convert()
        self.assertEqual(list(self.root.iterdir()), [self.source])
        for audio in (False, True):
            with self.subTest(audio=audio):
                command = ["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i",
                           "testsrc2=size=128x80:rate=12:duration=0.5"]
                if audio:
                    command.extend(["-f", "lavfi", "-i", "anullsrc=d=0.5", "-c:a", "pcm_s16le"])
                subprocess.run([*command, "-c:v", "prores_ks", "-profile:v", "3", "-threads", "1", self.source],
                               check=True, timeout=15)
                original = self.source.read_bytes()
                target = self.convert()
                self.assertEqual(original, self.source.read_bytes())
                self.assertEqual(target.stat().st_mode & 0o777, 0o600)
                streams = json.loads(subprocess.check_output(
                    ["ffprobe", "-v", "error", "-show_streams", "-of", "json", target], timeout=15))["streams"]
                self.assertEqual([s["codec_name"] for s in streams], ["h264", "aac"] if audio else ["h264"])
                self.assertEqual(streams[0]["nb_frames"], "6")
                self.assertEqual(streams[0]["pix_fmt"], "yuv420p")
