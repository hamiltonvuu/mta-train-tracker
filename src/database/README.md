# Database

Postgres migrations, applied by the server with [sqlx](https://github.com/launchbadge/sqlx).

- Add a change as `migrations/NNNN_what_it_does.sql`, numbered after the last one.
- The server applies new files when it starts, and records them in `_sqlx_migrations`.
- Never edit a file that has been applied anywhere: the server will refuse to migrate. Add a new one.
- There are no down migrations. To undo a change, add a migration that reverses it.
