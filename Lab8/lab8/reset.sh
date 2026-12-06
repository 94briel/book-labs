#!/bin/sh
docker compose --profile staging --profile batch --profile tools down --volumes --remove-orphans
