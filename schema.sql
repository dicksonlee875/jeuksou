-- D1 database "jeuksou-votes" (binding DB). Already applied; kept here for the record.
-- One row = one device's vote on one deal on one day. v is 1 (worked) or -1 (did not work).
-- voter is a short salted hash that changes every day; no IP address is stored.
CREATE TABLE IF NOT EXISTS votes (
  id    TEXT NOT NULL,
  day   TEXT NOT NULL,
  voter TEXT NOT NULL,
  v     INTEGER NOT NULL,
  PRIMARY KEY (id, day, voter)
);
CREATE INDEX IF NOT EXISTS votes_day ON votes (day);
CREATE INDEX IF NOT EXISTS votes_voter_day ON votes (voter, day);
