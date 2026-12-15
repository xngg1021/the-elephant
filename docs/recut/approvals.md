# Approval recovery

Each command binds its ordinal, target and original comment.
Consecutive commands share the text immediately following them. A changed command or
ambiguous legacy receipt stops delivery. A local lock serializes one checkout. The
ledger reserves durable commands before delivery. Independent publishers without that
ledger can still race if neither sees the other's comment.
