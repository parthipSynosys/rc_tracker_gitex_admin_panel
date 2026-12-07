import { expect, test } from '@playwright/test'

test('kiosk: register -> countdown -> live timer -> result (device simulator)', async ({ page, request }) => {
  // The link opens straight on the registration form
  await page.goto('/')
  await expect(page.getByRole('heading', { name: "Who's driving?" })).toBeVisible()
  await expect(page.getByTestId('track-banner')).toHaveCount(0, { timeout: 20_000 }) // simulator online, track free

  await page.getByLabel('Name').fill('Aisha Khan')
  await page.getByLabel('Mobile number').fill('050 123 4567')
  await expect(page.getByTestId('chances')).toHaveText('You have 3 of 3 chances left')
  const submit = page.getByRole('button', { name: 'Submit' })
  await expect(submit).toBeEnabled()
  await submit.click()

  // Countdown (6 -> 1 -> GO!) starts on the 201
  await expect(page.getByTestId('countdown')).toBeVisible()
  await expect(page.getByText('Attempt 1 of 3')).toBeVisible()
  await expect(page.getByTestId('countdown-value')).toHaveText(/^[1-6]$/)

  // Live: only the attempt and the track's countdown in MM:SS.mmm
  await expect(page.getByTestId('live')).toBeVisible({ timeout: 15_000 })
  await expect(page.getByTestId('clock')).toHaveText(/^00:(2\d|30)\.\d{3}$/)
  await expect(page.getByText('Time remaining')).toBeVisible()
  await expect(page.getByText('Live score')).toHaveCount(0)
  await expect(page.getByText('Braking')).toHaveCount(0)

  // Result: score exactly as the device computed it
  await expect(page.getByTestId('result')).toBeVisible({ timeout: 30_000 })
  await expect(page.getByTestId('final-score')).toHaveText(/^\d+(\.\d)?$/)
  const score = Number(await page.getByTestId('final-score').textContent())

  // No personal data persisted in the browser
  expect(await page.evaluate(() => [localStorage.length, sessionStorage.length])).toEqual([0, 0])

  // Done -> fresh, empty registration form
  await page.getByRole('button', { name: /^Done/ }).click()
  await expect(page.getByLabel('Name')).toHaveValue('')
  await expect(page.getByLabel('Mobile number')).toHaveValue('')

  // Score stored and ranked on the backend (masked phone)
  const lb = await (await request.get('/api/leaderboard')).json()
  expect(lb[0]).toMatchObject({ display_name: 'Aisha K.', phone_masked: '+971 •• ••• 4567', best_score: score })

  // Same phone in another format = same player: 2 of 3 left
  await page.getByLabel('Mobile number').fill('+971501234567')
  await expect(page.getByTestId('chances')).toHaveText('You have 2 of 3 chances left')
})
