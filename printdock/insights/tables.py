"""Schema shared by SQLite and MySQL deployments, with Unix seconds in UTC."""

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Column,
    Float,
    Index,
    Integer,
    MetaData,
    String,
    Table,
)

metadata = MetaData()
samples = Table(
    "ld_samples",
    metadata,
    Column("printer_id", String(64), primary_key=True),
    Column("ts", BigInteger, primary_key=True, index=True),
    Column("duration", Integer, nullable=False),
    Column("online", Boolean, nullable=False),
    Column("gcode_state", String(16)),
    Column("mc_percent", Integer),
    Column("mc_remaining_time", Integer),
    Column("layer_num", Integer),
    Column("total_layer_num", Integer),
    Column("nozzle_temper", Float),
    Column("bed_temper", Float),
    Column("nozzle_target_temper", Float),
    Column("bed_target_temper", Float),
    Column("wifi_dbm", Integer),
    Column("humidity_level", Integer),
    Column("min_remain", Integer),
    Column("print_error", BigInteger),
    Column("hms_count", Integer),
    Column("outcome", String(16)),
)
events = Table(
    "ld_events",
    metadata,
    Column("id", Integer, autoincrement=True, primary_key=True),
    Column("printer_id", String(64), nullable=False),
    Column("ts", BigInteger, nullable=False, index=True),
    Column("kind", String(64), nullable=False),
    Column("level", String(16), nullable=False),
    Column("message", String(512), nullable=False),
    Index("ld_events_by_printer", "printer_id", "id"),
    Index("ld_events_by_time", "printer_id", "ts"),
    sqlite_autoincrement=True,
)
overrides = Table(
    "ld_rule_settings",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("enabled", Boolean, nullable=False),
    Column("threshold", Integer),
)
checkpoints = Table(
    "ld_checkpoints",
    metadata,
    Column("printer_id", String(64), primary_key=True),
    Column("memory", JSON, nullable=False),
)
