-- Run as the owner of the sxc_demo schema in a disposable database.
CREATE TABLE sxc_demo.probe_facts (fact_id integer PRIMARY KEY, amount integer NOT NULL);
CREATE TABLE sxc_demo.probe_lines (line_id integer PRIMARY KEY, fact_id integer NOT NULL);
INSERT INTO sxc_demo.probe_facts VALUES (1, 10), (2, -10);
INSERT INTO sxc_demo.probe_lines VALUES (11, 1), (12, 1), (21, 2), (22, 2);
CREATE VIEW sxc_demo.probe_multiplied AS
    SELECT l.line_id, f.fact_id, f.amount FROM sxc_demo.probe_facts f
    JOIN sxc_demo.probe_lines l ON l.fact_id = f.fact_id;
CREATE VIEW sxc_demo.probe_once AS
    SELECT f.* FROM sxc_demo.probe_facts f
    WHERE EXISTS (SELECT 1 FROM sxc_demo.probe_lines l WHERE l.fact_id = f.fact_id);

CREATE TABLE sxc_demo.probe_observations (
    id integer PRIMARY KEY, item text NOT NULL, observed_on date NOT NULL, qty integer
);
INSERT INTO sxc_demo.probe_observations VALUES
    (1, 'A', DATE '2026-01-01', 5), (2, 'A', DATE '2026-01-02', 7),
    (3, 'B', DATE '2026-01-01', 3), (4, 'C', DATE '2026-01-03', 100);
CREATE VIEW sxc_demo.probe_history AS
    SELECT * FROM sxc_demo.probe_observations WHERE observed_on <= DATE '2026-01-02';
CREATE VIEW sxc_demo.probe_last_day AS
    SELECT * FROM sxc_demo.probe_history WHERE observed_on = (SELECT MAX(observed_on) FROM sxc_demo.probe_history);
CREATE VIEW sxc_demo.probe_latest AS
    SELECT DISTINCT ON (item) * FROM sxc_demo.probe_history ORDER BY item, observed_on DESC;
GRANT SELECT ON sxc_demo.probe_facts, sxc_demo.probe_lines, sxc_demo.probe_once, sxc_demo.probe_multiplied,
    sxc_demo.probe_observations, sxc_demo.probe_history, sxc_demo.probe_last_day, sxc_demo.probe_latest TO xc_check;
