# Pydantic request/response schemas live here, one module per domain
# concern. Schemas are the API's public contract and are kept separate from
# ORM models (app/models) so internal persistence shape can change without
# breaking the API, and vice versa.
