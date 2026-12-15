# Historical reconstruction

Run `sh kernel/historical.sh NEW_OUTPUT_DIR` in a full engine checkout.
Set `LEDGER` to a local Git repository containing the edition source
`b34eed2717e17fbf51e87968af1ac65c4b917c0e`. The historical inputs come only
from that commit. The separate SHA-256 receipt describes the current engine.
The command does not fetch missing inputs or consult a live checkout.
