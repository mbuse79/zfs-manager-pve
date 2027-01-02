Build from the corresponding source archive with Python 3 and dpkg-deb, non-root:
    python3 build.py package out
The source tree contains every packaged file, control data and maintainer hook. The build normalizes metadata to a fixed timestamp. No external build download is needed. Verify package SHA-256 against the published release manifest.
