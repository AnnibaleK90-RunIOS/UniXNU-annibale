#!/usr/bin/env python3
"""Stage NativeUsbDebug and idempotently add its console hooks to the XNU tree."""
from pathlib import Path
import shutil

device = Path(__file__).resolve().parents[1]
tree = Path.cwd()
work = tree / '.cache/xnu-work'
src = device / 'drivers/NativeUsbDebug'
dst = work / 'bsd/dev'
dst.mkdir(parents=True, exist_ok=True)
for name in ('native_usb_debug.c', 'native_usb_log.c', 'native_usb_log.h',
             'native_usb_network.h', 'vermeer_usb_protocol.h'):
    shutil.copy2(src / name, dst / name)

def patch(rel, old, new):
    p = work / rel
    s = p.read_text()
    if new in s:
        return
    if old not in s:
        raise SystemExit(f'NativeUsbDebug: pattern missing in {rel}: {old[:80]!r}')
    p.write_text(s.replace(old, new, 1))

patch('bsd/conf/files',
      'bsd/dev/random/randomdev.c\t\tstandard\n',
      'bsd/dev/random/randomdev.c\t\tstandard\n\n'
      'bsd/dev/native_usb_log.c\t\tstandard\n'
      'bsd/dev/native_usb_debug.c\t\tstandard\n')

# /chosen/root-matching may be published after bsd_init starts waiting.
patch('iokit/bsddev/IOKitBSDInit.cpp',
      '\tif ((regEntry = IORegistryEntry::fromPath( "/chosen", gIODTPlane ))) {\n',
      '\t/* UniXNU bring-up: /chosen may be published after bsd_init starts waiting. */\n'
      '\tfor (unsigned dtTry = 0; dtTry < 1200 && !matching; ++dtTry) {\n'
      '\tif ((regEntry = IORegistryEntry::fromPath( "/chosen", gIODTPlane ))) {\n')
patch('iokit/bsddev/IOKitBSDInit.cpp',
      '\t\t} while (false);\n\t\tOSSafeReleaseNULL(regEntry);\n\t}\n',
      '\t\t} while (false);\n\t\tOSSafeReleaseNULL(regEntry);\n\t}\n\tif (!matching) IOSleep(100);\n\t}\n')
# root media wait: poll existing services instead of relying on early wakeups.
oldwait = '''\tdo {
\t\tt.tv_sec = ROOTDEVICETIMEOUT;
\t\tt.tv_nsec = 0;
\t\tmatching->retain();
\t\tservice = IOService::waitForService( matching, &t );
\t\tif ((-1 != wdt) && (!service || (mountAttempts == 10))) {'''
newwait = '''\tdo {
\t\tt.tv_sec = ROOTDEVICETIMEOUT;
\t\tt.tv_nsec = 0;
\t\tmatching->retain();
\t\tservice = NULL;
\t\t{
\t\t\tunsigned attempts = (wdt == -1) ? 0xffffffffu : (unsigned)(ROOTDEVICETIMEOUT * 10);
\t\t\tfor (unsigned attempt = 0; !service && attempt < attempts; ++attempt) {
\t\t\t\tOSIterator *existing = IOService::getMatchingServices( matching );
\t\t\t\tif (existing) {
\t\t\t\t\tIOService *candidate = OSDynamicCast( IOService, existing->getNextObject() );
\t\t\t\t\tif (candidate) {
\t\t\t\t\t\tcandidate->retain();
\t\t\t\t\t\tservice = candidate;
\t\t\t\t\t}
\t\t\t\t\texisting->release();
\t\t\t\t}
\t\t\t\tif (!service) IOSleep( 100 );
\t\t\t}
\t\t}
\t\tmatching->release();
\t\tif ((-1 != wdt) && (!service || (mountAttempts == 10))) {'''
patch('iokit/bsddev/IOKitBSDInit.cpp', oldwait, newwait)

# start the USB debug transport before the root wait.
patch('bsd/kern/bsd_init.c',
      '\terr = IOFindBSDRoot(rootdevice, sizeof(rootdevice), &rootdev, &flags);',
      '\textern void native_usb_debug_start(void);\n'
      '\tnative_usb_debug_start();\n'
      '\terr = IOFindBSDRoot(rootdevice, sizeof(rootdevice), &rootdev, &flags);')

# console ring hooks
patch('osfmk/console/serial_console.c',
      'void\nconsole_write(char *str, int size)\n{\n\tif (disableConsoleOutput) {',
      'void\nconsole_write(char *str, int size)\n{\n'
      '\textern void native_usb_log_append(const char *, int);\n'
      '\tnative_usb_log_append(str, size);\n'
      '\tif (disableConsoleOutput) {')
patch('osfmk/console/serial_console.c',
      'void\nconsole_write_unbuffered(char c)\n{\n\tif (disableConsoleOutput) {',
      'void\nconsole_write_unbuffered(char c)\n{\n'
      '\textern void native_usb_log_append(const char *, int);\n'
      '\tnative_usb_log_append(&c, 1);\n'
      '\tif (disableConsoleOutput) {')

# panic flush
patch('osfmk/kern/debug.c',
      '#if defined(__x86_64__) && (DEVELOPMENT || DEBUG)\n\tread_lbr();\n#endif\n\n\t/* For very early panics before XNU serial initialization. */',
      '#if defined(__x86_64__) && (DEVELOPMENT || DEBUG)\n\tread_lbr();\n#endif\n\n'
      '\t{\n'
      '\t\textern void native_usb_debug_panic(const char *, unsigned long);\n'
      '\t\tchar usb_message[512];\n'
      '\t\tif (panic_format_str != NULL && panic_args != NULL) {\n'
      '\t\t\tva_list usb_args;\n'
      '\t\t\tva_copy(usb_args, *panic_args);\n'
      '\t\t\tvsnprintf(usb_message, sizeof(usb_message), panic_format_str, usb_args);\n'
      '\t\t\tva_end(usb_args);\n'
      '\t\t\tnative_usb_debug_panic(usb_message, panic_caller);\n'
      '\t\t} else {\n'
      '\t\t\tnative_usb_debug_panic(panic_format_str, panic_caller);\n'
      '\t\t}\n'
      '\t}\n\n'
      '\t/* For very early panics before XNU serial initialization. */')
print('NativeUsbDebug: sources staged and console hooks applied')
