# services/ — stateless service modules that sit between the FastAPI routers
# and the engine (agent/, rag/, calculators/). Each module is independently
# importable; none of them hold process-level state.
