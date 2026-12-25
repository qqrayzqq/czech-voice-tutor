import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync as read} from 'node:fs';
import {createAdminState,renderAdminView} from '../src/czech_tutor/api/static/admin.mjs';

test('admin initial state displays no fabricated statistics', () => {
  const view = renderAdminView(createAdminState());
  assert.match(view, /Загружаем/);
  assert.doesNotMatch(view, /\$0|0 из/);
});

test('one scheduler outside Vercel', () => {
  const config = JSON.parse(read('vercel.json','utf8'));
  assert.equal(config.git.deploymentEnabled, false);
  assert.equal(config.schedules, undefined);
  assert.equal(config.crons, undefined);
});
