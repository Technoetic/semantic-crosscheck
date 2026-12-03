-- Load into an empty, dedicated fixture database before running expect.
CREATE SCHEMA sxc_window;
CREATE TABLE sxc_window.orders (
    order_id integer PRIMARY KEY,
    part_id text NOT NULL,
    due_on date NOT NULL,
    status text NOT NULL,
    qty integer NOT NULL
);
INSERT INTO sxc_window.orders VALUES
    (1, 'MOVING', DATE '2025-12-31', 'FIRM', 40),
    (2, 'MOVING', DATE '2026-01-01', 'FIRM', 5),
    (3, 'MOVING', DATE '2026-01-02', 'FIRM', 7),
    (4, 'STEADY', DATE '2026-01-01', 'FIRM', 5),
    (5, 'STEADY', DATE '2026-01-02', 'DRAFT', 7);
