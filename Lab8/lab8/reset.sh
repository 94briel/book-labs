#!/bin/sh
docker compose --profile staging --profile tools down --volumes --remove-orphans
