-- Load into an empty disposable fixture database. Each line is a distinct occurrence.
CREATE SCHEMA sxc_temporal;
CREATE TABLE sxc_temporal.bom_line (
    line_id integer PRIMARY KEY,
    component text NOT NULL,
    valid_from date NOT NULL,
    valid_until date NOT NULL,
    CHECK (valid_from < valid_until)
);
INSERT INTO sxc_temporal.bom_line VALUES
    (1, 'BOLT', DATE '2026-01-01', DATE '2026-01-03'),
    (2, 'BOLT', DATE '2026-01-02', DATE '2026-01-04');
