# Manual deploy runbook (baseline)

This is the release process the pipeline replaces. Time it with
`python tools/stopwatch.py docs/runbooks/manual-deploy.md --kind deploy --out results/manual-deploy-<n>.json`
and follow it honestly: no shortcuts the pipeline doesn't also get.

The span measured matches the pipeline's: a commit on `main` until the new
version is serving and verified.

1. Pull the latest `main` and run the test suite locally (`make test`).
2. Build the image: `docker build -t gameday:$(git rev-parse HEAD) --build-arg APP_VERSION=$(git rev-parse HEAD) app`.
3. Log in to ECR: `aws ecr get-login-password | docker login --username AWS --password-stdin <registry>`.
4. Tag and push the image to ECR (`docker tag ...` then `docker push ...`).
5. Open a shell on the instance: `aws ssm start-session --target <instance-id>`.
6. On the instance, log in to ECR and `docker pull` the new tag.
7. Note the currently running tag (`docker ps`) in case you need to roll back.
8. Stop and remove the old container: `docker stop gameday && docker rm gameday`.
9. Start the new container with the full flag set (ports, `--restart`, awslogs options, env vars, chaos token from SSM).
10. Verify: `curl localhost/health` and `curl localhost/version` show the new SHA.
11. Check the CloudWatch log group for errors from the new container.
12. Record the deployed SHA and previous SHA in the release notes.
