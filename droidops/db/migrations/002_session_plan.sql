-- Plan de cada sesión: permite reanudar un lote que quedó incompleto (cable suelto,
-- cancelación) sabiendo exactamente qué faltaba.
CREATE TABLE session_plan_items (
  session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  seq INTEGER NOT NULL,
  target TEXT NOT NULL,
  action TEXT NOT NULL,
  value TEXT,
  status TEXT NOT NULL DEFAULT 'pendiente',   -- pendiente, hecha, fallida, omitida, bloqueada
  detail TEXT,
  action_log_id INTEGER REFERENCES actions_log(id) ON DELETE SET NULL,
  PRIMARY KEY (session_id, seq)
);

CREATE INDEX ix_plan_session_status ON session_plan_items(session_id, status);
