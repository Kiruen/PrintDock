"""Merge printer deltas and expose a bounded, credential-free projection."""

import copy
import math
import secrets

PRINT_FIELDS = [
    "gcode_state",
    "subtask_name",
    "print_type",
    "mc_percent",
    "mc_remaining_time",
    "layer_num",
    "total_layer_num",
    "stg_cur",
    "mc_print_stage",
    "mc_print_sub_stage",
    "nozzle_temper",
    "nozzle_target_temper",
    "bed_temper",
    "bed_target_temper",
    "chamber_temper",
    "nozzle_diameter",
    "nozzle_type",
    "spd_mag",
    "spd_lvl",
    "wifi_signal",
    "cooling_fan_speed",
    "heatbreak_fan_speed",
    "big_fan1_speed",
    "big_fan2_speed",
    "print_error",
    "sdcard",
    "ams_status",
    "ams_rfid_status",
    "hw_switch_state",
    "queue_number",
    "queue_total",
    "queue_est",
    "queue_sts",
    "gcode_file_prepare_percent",
]
TRAY_FIELDS = [
    "id",
    "tray_type",
    "tray_color",
    "remain",
    "tray_info_idx",
    "tray_sub_brands",
    "tray_weight",
    "tray_diameter",
    "nozzle_temp_min",
    "nozzle_temp_max",
    "k",
    "n",
]

HOME_BITS = {
    "homed_x": 0,
    "homed_y": 1,
    "homed_z": 2,
    "camera_recording": 5,
    "ams_calibrate_remain": 7,
    "sd_present": 8,
    "sd_abnormal": 9,
    "ams_auto_switch": 10,
    "prompt_sound": 17,
    "tangle_detection_supported": 19,
    "filament_tangled": 20,
    "motor_calibration_supported": 21,
}


def _hardware(report):
    bits = report.get("home_flag")
    result = {}
    if type(bits) is int and 0 <= bits < 2**32:
        result = {key: bool(bits & (1 << bit)) for key, bit in HOME_BITS.items()}
    flags = report.get("flag3")
    if type(flags) is int and 0 <= flags < 2**32:
        result["authorization_enabled"] = bool(flags & 0x10)
        result["authorization_supported"] = bool(flags & 0x10000)
    return result


def versions(modules):
    return {
        module["name"]: module["sw_ver"][:32]
        for module in _items(modules)
        if module.get("name") in ("ota", "mc", "esp32", "th", "ams/0", "ams/1", "ams/2", "ams/3")
        and isinstance(module.get("sw_ver"), str)
    }


def _fields(source, names):
    return {
        key: source[key]
        for key in names
        if key in source
        and (
            isinstance(source[key], (int, bool))
            or (isinstance(source[key], float) and math.isfinite(source[key]))
            or (isinstance(source[key], str) and len(source[key]) <= 512)
        )
    }


def _items(value):
    return [item for item in value[:64] if isinstance(item, dict)] if isinstance(value, list) else []


def _ams(data):
    ams = _fields(data, ("tray_now", "tray_tar", "tray_pre", "tray_exist_bits", "ams_exist_bits"))
    if isinstance(data.get("ams"), list):
        ams["ams"] = [
            {
                **_fields(unit, ("id", "humidity", "temp", "humidity_raw")),
                "tray": [_fields(tray, TRAY_FIELDS) for tray in _items(unit.get("tray"))],
            }
            for unit in _items(data["ams"])
        ]
    return ams


class Telemetry:
    """Owned by Device; caller holds the device condition lock."""

    def __init__(self):
        self.data = {}
        self.updated_at = None
        self.full_at = None
        self.full_revision = 0
        self._job = {}
        self._job_ref = None

    def accept(self, report: dict, now: float):
        if report.get("command") != "push_status":
            return
        data = _fields(report, PRINT_FIELDS)
        full = "gcode_state" in data and "nozzle_temper" in data and report.get("msg", 0) in (0, "0")
        if full:
            self.full_revision += 1
            self.full_at = now
            self.data = {}
        if "gcode_state" in report and "gcode_state" not in data:
            self.data.pop("gcode_state", None)
        # Bind commands to a particular job, not just the printer or a filename.
        # Keep cloud task ids out of public snapshots.
        job = _fields(report, ("subtask_id", "task_id", "subtask_name", "gcode_file"))
        active = data.get("gcode_state", self.data.get("gcode_state")) in ("RUNNING", "PAUSE")
        if not active or any(k in self._job and self._job[k] != v for k, v in job.items()):
            self._job = {}
            self._job_ref = None
        if active:
            self._job.update(job)
            if self._job.get("subtask_name") and self._job_ref is None:
                self._job_ref = secrets.token_hex(16)
        hardware = _hardware(report)
        if hardware:
            data["hardware"] = {**self.data.get("hardware", {}), **hardware}
        if isinstance(report.get("ams"), dict):
            data["ams"] = {**self.data.get("ams", {}), **_ams(report["ams"])}
        if isinstance(report.get("vt_tray"), dict):
            data["vt_tray"] = _fields(report["vt_tray"], TRAY_FIELDS)
        if "hms" in report:
            data["hms"] = [_fields(hms, ("attr", "code")) for hms in _items(report["hms"])]
        if isinstance(report.get("ipcam"), dict):
            data["ipcam"] = {
                **self.data.get("ipcam", {}),
                **_fields(
                    report["ipcam"],
                    ("ipcam_dev", "ipcam_record", "timelapse", "resolution"),
                ),
            }
        if "lights_report" in report:
            lights = [_fields(item, ("node", "mode")) for item in _items(report["lights_report"])]
            data["lights_report"] = lights
            data["light"] = next(
                (item.get("mode") for item in lights if item.get("node") == "chamber_light"),
                None,
            )
        # P1/A1 frequently send a push_status heartbeat containing only
        # sequence_id + msg. It proves the stream is alive, not that it is idle.
        if data or "msg" in report:
            self.updated_at = now
            self.data.update(data)

    def snapshot(self, now, connected, firmware):
        age = None if self.updated_at is None else max(0.0, now - self.updated_at)
        online = connected and self.full_at is not None and age is not None and age <= 45
        return {
            "light": None,
            **copy.deepcopy(self.data),
            "online": online,
            "age_s": round(age, 2) if age is not None else None,
            "firmware": firmware,
            "job_ref": self._job_ref if online else None,
        }
