-- Shared table for inspection types that the application triggers itself.
-- Right-of-Way stays in `reports`, because its Airflow DAG uses that table.

CREATE TABLE IF NOT EXISTS inspection_reports (
    id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    inspection_type VARCHAR(20) NOT NULL,
    report_name VARCHAR(100) NOT NULL,
    uav_id VARCHAR(50) NOT NULL,
    inspection_datetime DATETIME NOT NULL,
    status VARCHAR(50) NOT NULL DEFAULT 'Uploading',
    error_message VARCHAR(500) NULL,
    pipeline_run_id VARCHAR(250) NULL,
    triggered_at DATETIME NULL,
    input_path VARCHAR(500) NOT NULL,
    output_path VARCHAR(500) NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY unique_report_name (inspection_type, report_name),
    KEY status_lookup (inspection_type, status)
);

-- One table like this per inspection type, for its own parameters

CREATE TABLE IF NOT EXISTS solar_report_details (
    report_id INT NOT NULL PRIMARY KEY,
    drone_model VARCHAR(100) NOT NULL,
    inspection_site VARCHAR(200) NOT NULL,
    FOREIGN KEY (report_id) REFERENCES inspection_reports(id) ON DELETE CASCADE
);

-- Added without a default first, so existing rows keep NULL and do not get
-- the time of this migration

ALTER TABLE reports
    ADD COLUMN created_at DATETIME NULL,
    ADD COLUMN updated_at DATETIME NULL ON UPDATE CURRENT_TIMESTAMP;

ALTER TABLE reports
    MODIFY COLUMN created_at DATETIME NULL DEFAULT CURRENT_TIMESTAMP;
