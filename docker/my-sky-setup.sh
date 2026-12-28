#!/bin/sh
# docker exec my-sky my-sky-setup code        shows the code for the Settings page
# docker exec my-sky my-sky-setup code new    makes a new one
case "$*" in
    code|"code new") exec python3 /usr/share/my-sky/setup.py "$@" ;;
    *) echo "For Docker, the location and the receiver are in compose.yml. Change them there, then run: docker compose up -d"
       echo "The code for the Settings page: docker exec my-sky my-sky-setup code"; exit 2 ;;
esac
