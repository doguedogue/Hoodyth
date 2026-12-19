const fs = require("node:fs");

module.exports = async () => {
  const databasePath = process.env.PLAYWRIGHT_DATABASE_PATH;
  if (databasePath) {
    for (const suffix of ["", "-shm", "-wal"]) {
      fs.rmSync(`${databasePath}${suffix}`, { force: true });
    }
  }

  const authDirectory = process.env.PLAYWRIGHT_AUTH_DIRECTORY;
  if (authDirectory) {
    fs.rmSync(authDirectory, { recursive: true, force: true });
  }
};
