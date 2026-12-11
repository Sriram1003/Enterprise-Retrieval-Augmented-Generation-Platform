import { expect, test } from 'vitest';
import { uploadProblem } from './uploadRules';

test('upload rules use the server-supplied size', () => {
  expect(uploadProblem({ name: 'x.txt', size: 1048577 }, 1048576)).toContain('1 MiB');
  expect(uploadProblem({ name: 'x.txt', size: 1048576 }, 1048576)).toBeNull();
});

test('unsupported extensions are rejected and allowed case variants work', () => {
  expect(uploadProblem({ name: 'x.exe', size: 10 }, 1048576)).toContain('Only PDF');
  expect(uploadProblem({ name: 'x.PDF', size: 10 }, 1048576)).toBeNull();
});
