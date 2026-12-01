-- D1 database "jeuksou-votes" (binding DB). Already applied; kept here for the record.
-- One row = one device's vote on one deal, with the day it was cast. v is 1 (worked) or -1 (did not work).
-- A new vote replaces the device's earlier one. voter is a short hash of the IP address and a secret
-- salt (VOTE_SALT, kept in the Cloudflare dashboard); no IP address is stored.
CREATE TABLE IF NOT EXISTS votes (
  id    TEXT NOT NULL,
  day   TEXT NOT NULL,
  voter TEXT NOT NULL,
  v     INTEGER NOT NULL,
  PRIMARY KEY (id, day, voter)
);
CREATE INDEX IF NOT EXISTS votes_day ON votes (day);
CREATE INDEX IF NOT EXISTS votes_voter_day ON votes (voter, day);
