"""How long one push may last, and the lease that names its attempt."""

# The scheduler pushes again a delivery still pending at the end of its lease
LEASE_SECONDS = 180
# One push in all: connection, files or request, reload command. The rest of the lease records its outcome.
PUSH_SECONDS = LEASE_SECONDS - 30
