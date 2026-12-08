-- Baseline schema of drovision_db.
--
-- Every inspection type shares inspection_reports. Its own parameters go in
-- a <type>_report_details table. To add a type: a row in inspection_types,
-- its allowed drone models, and a details table.


-- Reference data ----------------------------------------------------

CREATE TABLE inspection_types (
    code VARCHAR(20) NOT NULL PRIMARY KEY,
    display_name VARCHAR(100) NOT NULL
);

CREATE TABLE drone_models (
    id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    UNIQUE KEY unique_drone_model_name (name)
);

-- The drone models a user may choose for each inspection type
CREATE TABLE inspection_type_drone_models (
    inspection_type VARCHAR(20) NOT NULL,
    drone_model_id INT NOT NULL,
    PRIMARY KEY (inspection_type, drone_model_id),
    FOREIGN KEY (inspection_type) REFERENCES inspection_types(code),
    FOREIGN KEY (drone_model_id) REFERENCES drone_models(id)
);

INSERT INTO inspection_types (code, display_name) VALUES
    ('row', 'Right-of-Way'),
    ('solar', 'Solar Panel');

INSERT INTO drone_models (name) VALUES
    ('DrN-25'),
    ('DJI M4T'),
    ('DJI M4TD');

INSERT INTO inspection_type_drone_models (inspection_type, drone_model_id)
SELECT 'row', id FROM drone_models WHERE name IN ('DrN-25');

INSERT INTO inspection_type_drone_models (inspection_type, drone_model_id)
SELECT 'solar', id FROM drone_models WHERE name IN ('DJI M4T', 'DJI M4TD', 'DrN-25');


-- Reports -----------------------------------------------------------

CREATE TABLE inspection_reports (
    id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    inspection_type VARCHAR(20) NOT NULL,
    report_name VARCHAR(100) NOT NULL,
    uav_id VARCHAR(50) NOT NULL,
    drone_model_id INT NOT NULL,
    inspection_datetime DATETIME NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'Queued',
    error_message VARCHAR(500) NULL,
    pipeline_run_id VARCHAR(250) NULL,
    triggered_at DATETIME NULL,
    input_path VARCHAR(500) NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY unique_report_name (inspection_type, report_name),
    KEY status_lookup (inspection_type, status),
    KEY inspection_date_lookup (inspection_type, inspection_datetime),
    CONSTRAINT valid_status CHECK (
        status IN ('Uploading', 'Queued', 'Processing', 'Completed', 'Failed')
    ),
    FOREIGN KEY (inspection_type) REFERENCES inspection_types(code),
    -- Refuses a drone model that is not allowed for the inspection type
    FOREIGN KEY (inspection_type, drone_model_id)
        REFERENCES inspection_type_drone_models(inspection_type, drone_model_id)
);

-- Output files. kind is report, video or debug.
CREATE TABLE report_outputs (
    report_id INT NOT NULL,
    kind VARCHAR(20) NOT NULL,
    path VARCHAR(500) NOT NULL,
    PRIMARY KEY (report_id, kind),
    FOREIGN KEY (report_id) REFERENCES inspection_reports(id) ON DELETE CASCADE
);


-- Parameters per inspection type ------------------------------------

-- pipeline_filename is <uav>_<date>_<time>_<clearance>, the name the
-- Right-of-Way pipeline works with. Unique, so that combination is unique.
CREATE TABLE row_report_details (
    report_id INT NOT NULL PRIMARY KEY,
    safe_clearance_distance SMALLINT UNSIGNED NOT NULL,
    pipeline_filename VARCHAR(250) NOT NULL,
    UNIQUE KEY unique_pipeline_filename (pipeline_filename),
    CONSTRAINT valid_clearance CHECK (safe_clearance_distance <= 200),
    FOREIGN KEY (report_id) REFERENCES inspection_reports(id) ON DELETE CASCADE
);

CREATE TABLE solar_report_details (
    report_id INT NOT NULL PRIMARY KEY,
    inspection_site VARCHAR(200) NOT NULL,
    FOREIGN KEY (report_id) REFERENCES inspection_reports(id) ON DELETE CASCADE
);
