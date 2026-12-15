# Fork ledger verification

This ledger keeps the fork's original 83 files at their original paths. Its first
parent is the [fork archive](https://github.com/xngg1021/the-elephant/tree/a18f708893dafe303cfc2ad5a01eb0a9fc6bc1f0).
The second parent is the [historical ARK input](https://github.com/xngg1021/the-elephant/tree/b34eed2717e17fbf51e87968af1ac65c4b917c0e)
needed to rebuild the map from a clean fetch. The two histories are retained.
The working tree imports the original graph and decision files only. Fork watch
and packet state start empty. No upstream approvals, queue or comments are active.

## Historical records

- [Fork index and original PR 1 receipts](../NAVIGATION.md)
- [Prior fork edition](../archive/supersessions.json) with 22 normalized export pairs
- [ARK 3.1.0 edition checksum](../archive/ark-3.1.0-edition-1.sha256.txt) for the map over 23 original pairs
- [Scope of the existing archive](../archive/history-scope.md)

Some observations occur in both editions. Counting both sets of files cannot
establish the number of independent observations. Ten original graph digests
require the documented reconstruction. The original bytes remain unchanged.
The edition is rebuilt in a disposable checkout. A matching checksum alone
does not establish that a deployment or a scheduled run succeeded.
