const fs = require("node:fs");

module.exports = async () => {
  const databasePath = process.env.PLAYWRIGHT_DATABASE_PATH;
  if (!databasePath) return;

  for (const suffix of ["", "-shm", "-wal"]) {
    fs.rmSync(`${databasePath}${suffix}`, { force: true });
  }
};
