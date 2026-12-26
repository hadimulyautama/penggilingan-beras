"""Source-locked read-only QC detail contract; estimation remains Native."""
SOURCE='3a72ceef7bebbfa4a3f71d7681de791d2ba477c2777e07605e466fc78c200904'
BUILD_SOURCES={'app/services/qc_sosoh.py': '39640a81ac3cc92491fb16d662ecdd520e353f29f23244e54cb5fe1945510076', 'app/services/spesifikasi_beras.py': 'b695bfda49ec3facc6311f02f682c940c3320f2e286c469ce30dfd4c18940e99', 'app/services/jenis_hasil_samping.py': '507663254a9857ffbf1049783d71f5b317fc78f43b010258398e1030f248ecbd', 'app/services/cakupan_fasilitas.py': '4d86bc8575f4fd49253de824dc3a17dda9ae5505cbfbeb05ecd0660ec50d9271', 'app/models/cermin.py': 'e5d2bad371986c80304a639e6fd288fdd3632cff8fa09e8b697df113dda3f2a9', 'backend/src/persistence/pembaca/qc_sql.json': 'e0e52ebb24d9d73769788061cd612e00896a2aaf197f1118e4e562814353b3a7'}

# Build-only SQL is compiled into the reader; runtime contains the Native app.
SOURCES={p:sha for p,sha in BUILD_SOURCES.items() if p.startswith("app/")}
