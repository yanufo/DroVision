"""Reference data: inspection types and the drone models allowed for each."""

from database.connection import transaction


def get_drone_models(inspection_type):
    """Names of the drone models allowed for an inspection type, in order."""
    with transaction() as cursor:
        cursor.execute(
            """
            SELECT m.name
            FROM inspection_type_drone_models AS a
            JOIN drone_models AS m ON m.id = a.drone_model_id
            WHERE a.inspection_type = %s
            ORDER BY m.name
            """,
            (inspection_type,),
        )
        return [row["name"] for row in cursor.fetchall()]
