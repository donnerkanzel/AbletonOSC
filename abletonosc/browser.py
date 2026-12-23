import os
import unicodedata
from typing import Tuple, Optional, List

import Live

from .handler import AbletonOSCHandler

USER_LIBRARY_ROOT = os.path.realpath(os.path.expanduser("~/Music/Ableton/User Library"))


def _inside_user_library(path: str) -> bool:
    """True if `path` (symlinks resolved) lies below the User Library root."""
    real = os.path.realpath(path)
    return os.path.commonpath([real, USER_LIBRARY_ROOT]) == USER_LIBRARY_ROOT


def _norm(s: str) -> str:
    return unicodedata.normalize("NFC", s).casefold()


class BrowserHandler(AbletonOSCHandler):
    """
    Load audio files from the Ableton User Library into the running set.

        /live/browser/find_sample (path)            -> (found, uri)
        /live/browser/load_sample (path, track_name) -> (status, track_index, message)

    status is one of "ok", "not_found" (Live's browser has not indexed the file),
    "error".
    """

    def __init__(self, manager):
        super().__init__(manager)
        self.class_identifier = "browser"

    def init_api(self):
        self.osc_server.add_handler("/live/browser/find_sample", self.find_sample)
        self.osc_server.add_handler("/live/browser/load_sample", self.load_sample)
        self.osc_server.add_handler("/live/track/insert_device", self.insert_device)
        self.osc_server.add_handler("/live/device/get/automation_states", self.automation_states)
        self.osc_server.add_handler("/live/track/duplicate_clip_to_arrangement", self.clip_to_arrangement)
        self.osc_server.add_handler("/live/clip_slot/create_audio_clip", self.create_audio_clip)
        self.osc_server.add_handler("/live/clip/describe", self.describe_clip)
        self.osc_server.add_handler("/live/clip/set_warp_markers", self.set_warp_markers)

    def insert_device(self, params: Tuple) -> Tuple:
        """(track_index, device_name[, device_index]) -> stock device via Track.insert_device (Live 12.3+)."""
        try:
            track = self.song.tracks[int(params[0])]
            index = int(params[2]) if len(params) > 2 else len(track.devices)
            track.insert_device(str(params[1]), index)
            return ("ok", index, ", ".join(d.name for d in track.devices))
        except Exception as e:
            self.logger.error("AbletonOSC: insert_device failed: %s" % e)
            return ("error", -1, str(e))

    def clip_to_arrangement(self, params: Tuple) -> Tuple:
        """(track_index, slot_index[, time_beats]) -> copy a session clip into the arrangement."""
        try:
            track = self.song.tracks[int(params[0])]
            clip = track.clip_slots[int(params[1])].clip
            if clip is None:
                return ("error", "no clip in that slot")
            t = float(params[2]) if len(params) > 2 else 0.0
            track.duplicate_clip_to_arrangement(clip, t)
            return ("ok", len(track.arrangement_clips))
        except Exception as e:
            self.logger.error("AbletonOSC: clip_to_arrangement failed: %s" % e)
            return ("error", str(e))

    def _clip(self, params: Tuple):
        """(track_index, slot_index) -> session clip; slot_index < 0 -> arrangement clip -(n+1)."""
        track = self.song.tracks[int(params[0])]
        i = int(params[1])
        if i < 0:
            return track.arrangement_clips[-i - 1]
        return track.clip_slots[i].clip

    def create_audio_clip(self, params: Tuple) -> Tuple:
        """(track_index, slot_index, path) -> audio clip from any absolute file path."""
        try:
            path = str(params[2])
            if not os.path.isfile(path):
                return ("not_found", path)
            slot = self.song.tracks[int(params[0])].clip_slots[int(params[1])]
            slot.create_audio_clip(path)
            return ("ok", int(slot.has_clip))
        except Exception as e:
            self.logger.error("AbletonOSC: create_audio_clip failed: %s" % e)
            return ("error", str(e))

    def describe_clip(self, params: Tuple) -> Tuple:
        """(track_index, slot_index[, attr]) -> warp-related API names, or the doc of one attr."""
        try:
            clip = self._clip(params)
            if len(params) > 2:
                return ("ok", str(getattr(type(clip), str(params[2])).__doc__))
            names = [n for n in dir(clip) if "warp" in n or "marker" in n]
            wm = ["%.6f>%.6f" % (m.sample_time, m.beat_time) for m in clip.warp_markers]
            return ("ok", ",".join(names), ";".join(wm), ",".join(dir(Live.Clip)))
        except Exception as e:
            return ("error", str(e))

    def set_warp_markers(self, params: Tuple) -> Tuple:
        """(track_index, slot_index, warp_mode, "sec>beat;sec>beat;...") -> replace the clip's warp markers.

        Markers must be sorted. Existing markers that are not at one of the new beat
        times are removed after the new ones are in place.
        """
        try:
            clip = self._clip(params)
            clip.warping = True
            if int(params[2]) >= 0:
                clip.warp_mode = int(params[2])
            want = [tuple(float(x) for x in pair.split(">")) for pair in str(params[3]).split(";") if pair]
            for m in list(clip.warp_markers):
                try:
                    clip.remove_warp_marker(m.beat_time)
                except Exception:
                    pass
            # two markers always remain; move them far out of the way, add ours, then drop them
            for sec, beat in want:
                try:
                    clip.add_warp_marker({"sample_time": sec, "beat_time": beat})
                except Exception:
                    clip.add_warp_marker(Live.Clip.WarpMarker(sec, beat))
            keep = set(round(b, 4) for _, b in want)
            for m in list(clip.warp_markers):
                if round(m.beat_time, 4) not in keep:
                    try:
                        clip.remove_warp_marker(m.beat_time)
                    except Exception:
                        pass
            return ("ok", ";".join("%.6f>%.6f" % (m.sample_time, m.beat_time) for m in clip.warp_markers))
        except Exception as e:
            self.logger.error("AbletonOSC: set_warp_markers failed: %s" % e)
            return ("error", str(e))

    def automation_states(self, params: Tuple) -> Tuple:
        """(track_index, device_index) -> automation_state per parameter (0 none, 1 playing, 2 overridden)."""
        try:
            dev = self.song.tracks[int(params[0])].devices[int(params[1])]
            return tuple(int(p.automation_state) for p in dev.parameters)
        except Exception as e:
            return ("error", str(e))

    # ------------------------------------------------------------------
    # Browser lookup
    # ------------------------------------------------------------------
    def _relative_parts(self, path: str) -> Optional[List[str]]:
        """Path components below the User Library root, or None if outside it."""
        candidates = [os.path.abspath(path), os.path.realpath(path)]
        for cand in candidates:
            for root in (USER_LIBRARY_ROOT, os.path.abspath(os.path.expanduser("~/Music/Ableton/User Library"))):
                rel = os.path.relpath(cand, root)
                if not rel.startswith(".."):
                    return [p for p in rel.split(os.sep) if p]
        return None

    def _resolve_item(self, path: str):
        """Walk Live's browser along the path. Returns (item, reason)."""
        parts = self._relative_parts(path)
        if not parts:
            return None, "path is not inside the Ableton User Library: %s" % path
        app = Live.Application.get_application()
        node = app.browser.user_library
        for i, part in enumerate(parts):
            last = (i == len(parts) - 1)
            want = _norm(part)
            want_stem = _norm(os.path.splitext(part)[0]) if last else None
            match = None
            for child in node.children:
                cname = _norm(child.name)
                if cname == want or (last and want_stem is not None and cname == want_stem):
                    # Prefer exact name match; for the last component also require non-folder
                    if last and child.is_folder:
                        continue
                    match = child
                    if cname == want:
                        break
            if match is None:
                return None, "no browser item '%s' under '%s'" % (part, node.name)
            node = match
        return node, ""

    def find_sample(self, params: Tuple) -> Tuple:
        try:
            item, reason = self._resolve_item(str(params[0]))
            if item is None:
                self.logger.info("find_sample: %s" % reason)
                return (0, "")
            return (1, str(item.uri))
        except Exception as e:
            self.logger.error("AbletonOSC: find_sample failed: %s" % e)
            return (0, "")

    # ------------------------------------------------------------------
    # Loading
    # ------------------------------------------------------------------
    def load_sample(self, params: Tuple) -> Tuple:
        """
        Create a new audio track at the end of the set and put the file in its first
        clip slot as an audio clip.

        Browser.load_item() loads into the *selected track / highlighted slot of the
        visible view*; with the Arrangement view showing (and no way to make that
        deterministic without touching the UI) it does not create a session clip.
        ClipSlot.create_audio_clip(path) is synchronous and does not depend on any
        selection or view state, so it is the primary path; load_item is only used as
        a fallback when create_audio_clip is unavailable (older Live versions).
        """
        created_idx = None
        created_track = None
        try:
            path = str(params[0])
            track_name = str(params[1]) if len(params) > 1 else ""

            if not _inside_user_library(path):
                msg = "path is not inside the Ableton User Library: %s" % path
                self.logger.info("load_sample: refused: %s" % msg)
                return ("error", -1, msg)
            if not os.path.isfile(path):
                msg = "file does not exist: %s" % path
                self.logger.info("load_sample: not_found: %s" % msg)
                return ("not_found", -1, msg)

            song = self.song
            idx = len(song.tracks)
            song.create_audio_track(-1)
            created_idx = idx
            track = song.tracks[idx]
            created_track = track
            track.name = track_name or os.path.splitext(os.path.basename(path))[0]

            slot_index = None
            for i, slot in enumerate(track.clip_slots):
                if not slot.has_clip:
                    slot_index = i
                    break
            if slot_index is None:
                raise RuntimeError("new track has no empty clip slot")
            slot = track.clip_slots[slot_index]

            method = "create_audio_clip"
            if hasattr(slot, "create_audio_clip"):
                slot.create_audio_clip(path)
            else:
                method = "browser.load_item"
                item, reason = self._resolve_item(path)
                if item is None:
                    raise RuntimeError("create_audio_clip unavailable and %s" % reason)
                song.view.selected_track = track
                song.view.highlighted_clip_slot = slot
                Live.Application.get_application().browser.load_item(item)

            has_clip = bool(slot.has_clip)
            try:
                n_arr = len(track.arrangement_clips)
            except Exception:
                n_arr = -1
            msg = "%s: track %d slot %d has_clip=%s arrangement_clips=%d devices=%s" % (
                method, idx, slot_index, has_clip, n_arr, [d.name for d in track.devices])
            self.logger.info("load_sample: " + msg)
            if not has_clip:
                raise RuntimeError("no clip appeared in slot (%s)" % msg)
            return ("ok", idx, msg)
        except Exception as e:
            self.logger.error("AbletonOSC: load_sample failed: %s" % e)
            if created_idx is not None:
                try:
                    # delete the track we created, wherever it ended up
                    tracks = list(self.song.tracks)
                    if created_track is not None and created_track in tracks:
                        created_idx = tracks.index(created_track)
                    self.song.delete_track(created_idx)
                except Exception as e2:
                    self.logger.error("AbletonOSC: cleanup of track %d failed: %s" % (created_idx, e2))
            return ("error", -1, str(e))
