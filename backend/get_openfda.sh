#for y in 2006 2008 2010 2012 2014 2016 2018 2020 2022 2024 2026; do
#  uv run --no-sync python -m src.cli sync openfda \
#    --from "${y}-01-01" --to "$((y+1))-12-31"
#done

#for y in $(seq 2006 2026); do
#  uv run --no-sync python -m src.cli sync cninfo \
#    --from "${y}-01-01" --to "${y}-12-31"
#  uv run --no-sync python -m src.cli sync hkexnews \
#    --from "${y}-01-01" --to "${y}-12-31"
#done

uv run --no-sync python -m src.cli sync sec-edgar \
  --from 2006-01-01 --to 2026-12-31 --include-annual
