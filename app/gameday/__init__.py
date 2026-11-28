"""GameDay scoreboard service.

A small HTTP API that tracks games and scores. It is intentionally simple: the
point of this project is the delivery pipeline around it (Docker, ECR, EC2,
Terraform, CloudWatch, health checks and automated rollback), so the service
exposes the hooks that pipeline needs:

* ``GET /health``  - liveness probe used by Docker, the deploy gate and the
  on-host watchdog.
* ``GET /ready``   - readiness probe (false until warm-up finishes).
* ``GET /version`` - image version / git SHA so a deploy can be verified.
* ``/chaos/*``     - fault injection used during GameDay exercises (disabled
  unless ``CHAOS_ENABLED=true`` and the caller sends ``X-Chaos-Token``).
"""

from .app import create_app

__all__ = ["create_app"]
