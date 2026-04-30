#!/bin/bash

mkdir -p layer
cd layer
if [ "$(ls -A .)" ]; then
   echo "Directory is not empty, removing contents..."
   rm -r ./*
else
   echo "Directory is empty or does not exist. No action required."
fi
cd ..
pip install --platform manylinux2014_x86_64 --python-version 3.12 -r src/requirements.txt -t layer/python/lib/python3.12/site-packages/ --only-binary=:all:
echo pwd
