-- Notifications shown under the bell in the UI: a report Completed or Failed.
--
-- There are no user accounts, so read_at is shared by everyone. report_name
-- and inspection_type are copied so a notification reads on its own. Deleting
-- the report removes its notifications.

CREATE TABLE notifications (
    id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    report_id INT NOT NULL,
    inspection_type VARCHAR(20) NOT NULL,
    report_name VARCHAR(100) NOT NULL,
    status VARCHAR(20) NOT NULL,
    message VARCHAR(500) NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    read_at DATETIME NULL,
    KEY unread_lookup (read_at, id),
    CONSTRAINT valid_notification_status CHECK (status IN ('Completed', 'Failed')),
    FOREIGN KEY (report_id) REFERENCES inspection_reports(id) ON DELETE CASCADE
);
