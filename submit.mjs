import { linkSync, readFileSync, renameSync, unlinkSync, writeFileSync } from 'node:fs';
import { randomUUID } from 'node:crypto';

const { deadline, fixedWindow } = JSON.parse(readFileSync('budget.json'));
const remaining = () => Math.max(0, (deadline - Date.now()) / 1000);
const action = process.argv[2] ?? 'status';
if (action === 'status') {
  console.log({ secondsLeft: remaining() });
} else {
  if (!['checkpoint', fixedWindow ? 'save' : 'final'].includes(action) || !remaining()) throw Error('Invalid or late submission');
  const source = readFileSync('retriever.mjs');
  if (!source.length || source.length > 64000 || source.includes(0)) throw Error('Invalid module size or NUL');
  const temp = '.pending-' + randomUUID();
  writeFileSync(temp, source, {flag: 'wx'});
  if (action === 'save') {
    renameSync(temp, 'candidate.mjs');
    console.log('Candidate queued. Continue testing. Seconds left', remaining());
    process.exit(0);
  }
  try {
    linkSync(temp, action + '.mjs');
  } finally {
    unlinkSync(temp);
  }
  console.log(action, 'queued once. Time left (seconds)', remaining());
  if (action === 'checkpoint') {
    while (remaining()) {
      try {
        console.log(readFileSync('feedback.json', 'utf8'));
        break;
      } catch (e) {
        if (e.code !== 'ENOENT') throw e;
      }
      await new Promise(resolve => setTimeout(resolve, 200));
    }
    console.log({secondsLeft: remaining()});
  }
}
