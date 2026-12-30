// help of the encrypted boot loader (Boot loader tab, button "?"); keep in step with bootloader.X/README.md
export const SECURE_HELP = [
  { title: '1. What it protects', body: [
    'The encrypted boot loader is optional. With the box unticked everything works as before.',
    ['Update files are encrypted: a copied .sbin file does not reveal the firmware.',
      'Only images signed with your key file are accepted and started.',
      'Older firmware is refused (security version).',
      'A programmer cannot read the firmware out of the chip.',
      'X2Cscope is locked, so the firmware cannot be read over the UART either.'],
    'Not protected against: fault injection, power analysis or opening the chip. All boards of one key file share one '
      + 'decryption key: somebody who extracts it from one board can read your firmware, but still cannot sign images.',
  ] },
  { title: '2. Setting it up', body: [
    ['Commission the motor first, with the plain boot loader. Turnkey tuning is not available on a secured board.',
      'Tick "Encrypted boot loader".',
      'Press "Create keys...", choose a file outside the project folder and a passphrase of at least 8 characters.',
      'Press "Back up keys..." and keep the copy and the passphrase in two safe places.',
      'Menu Options > First installation > Program boot loader + mb_float firmware. This erases the chip.'],
    'For your own generated project: install first, then press "Generated project" and "Update firmware".',
  ] },
  { title: '3. Updating firmware', body: [
    ['Press "Harness build" or "Generated project": the application is built for the encrypted boot loader.',
      'Press "Update firmware" and enter the passphrase. The file is encrypted and signed, then sent.'],
    'Security version: the board remembers the highest one it has installed and refuses lower ones. Keep it unchanged for '
      + 'normal updates. Raise it when an older release must never be installed again, for example after a safety or '
      + 'security fix. It cannot be lowered again on that board.',
    'An update takes longer than a plain one, and every start of the board takes a moment longer because the whole '
      + 'application is checked.',
  ] },
  { title: '4. Tuning (unlock)', body: [
    'A secured board does not answer X2Cscope until it is unlocked.',
    'Press "Connect" and enter the passphrase when asked, or press "Unlock board". The motor must be stopped.',
    'The board locks again after a reset, or after 60 s without traffic on the UART. An unlocked board gives full access '
      + 'to its memory, including the firmware.',
  ] },
  { title: '5. Recovery, back to plain', body: [
    'Interrupted or refused update: the board stays in the boot loader (LED1 on). Untick "Request the boot loader" and '
      + 'send the image again. A wrong or damaged image is refused before anything is erased.',
    'Back to the plain boot loader (not possible after a permanent lock): untick "Encrypted boot loader", then Options > '
      + 'First installation. This erases the chip, including the keys in it and the version counter.',
    'If the programmer reports a failure on a secured chip, run the programming a second time: removing the read '
      + 'protection takes a full erase first.',
  ] },
  { title: '6. Permanent lock', body: [
    'The permanent lock is a separate box in the First installation window. It cannot be undone, by anybody.',
    ['A programmer or debugger can never erase or program the chip again.',
      'The boot loader can never be changed, not even to fix a fault in it.',
      'You cannot go back to the plain boot loader.',
      'Updates over the UART with your key file are the only way to change the firmware.'],
    'Test the whole cycle (install, update, unlock, recovery) without the permanent lock first.',
  ] },
  { title: '7. Lost key or passphrase', body: [
    'There is no back door and no passphrase reset.',
    ['Recoverable board: erase and install it again with a new key file (Options > First installation).',
      'Permanently locked board: it keeps running its last firmware and can never be updated again.'],
    'Never put the key file or the folder "_secure" of a project into version control, and do not pass on a secured boot '
      + 'loader hex file: it contains the decryption key.',
  ] },
];
