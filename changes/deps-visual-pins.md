### Security

- The `modern-web-guidance` skill no longer sends Google usage data: devkit adds `--telemetry=false` to every call
  of its pinned package, so the agent's searches and the guides it reads stay on the Mac. Run
  `dev install --only skills` to get the new copy. Skills and plugins describes how to turn it back on.
