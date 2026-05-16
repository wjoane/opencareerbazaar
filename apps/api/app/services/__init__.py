"""Application service classes.

Service classes hold business logic. Route handlers and Celery tasks
are thin wrappers that resolve dependencies (DB sessions, HTTP clients,
artifact stores) and invoke service methods.
"""
