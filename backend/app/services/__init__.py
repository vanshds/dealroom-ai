# Business/service logic lives here, one module per domain concern
# (e.g. valuation_service.py, screening_service.py). Route handlers call
# into services; services call into app/db and app/models. Deterministic
# financial computation (pandas/numpy) and AI-assisted logic must live in
# clearly separate service modules - never mixed in the same function.
