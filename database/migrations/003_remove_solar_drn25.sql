-- The Solar pipeline cannot decode DrN-25 thermal data yet, so DrN-25 is not
-- offered for Solar. DrN-25 stays for Right-of-Way.

DELETE FROM inspection_type_drone_models
WHERE inspection_type = 'solar'
  AND drone_model_id = (SELECT id FROM drone_models WHERE name = 'DrN-25');
