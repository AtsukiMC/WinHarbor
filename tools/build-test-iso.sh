#!/bin/sh
# Use only files in a fresh build directory. Never mount media or touch boot settings.
set -eu
cd "$(dirname "$0")/.."
umask 077
mkdir -p build
directory=$(mktemp -d "$PWD/build/uefi.XXXXXXXX")
trap 'rm -rf -- "$directory"' EXIT
mkdir -p "$directory/iso/boot/grub"
config="$directory/iso/boot/grub/grub.cfg"
cat > "$config" <<'GRUB'
set default=0
set timeout=90
menuentry "WinHarbor UEFI boot test - Power off" {
    halt
}
GRUB
image="$directory/iso/efi.img"
truncate -s 16M "$image"
/usr/sbin/mkfs.vfat "$image"
mmd -i "$image" ::/EFI ::/EFI/BOOT
mcopy -i "$image" /usr/lib/shim/shimx64.efi.signed ::/EFI/BOOT/BOOTX64.EFI
mcopy -i "$image" /usr/lib/grub/x86_64-efi-signed/gcdx64.efi.signed ::/EFI/BOOT/grubx64.efi
mcopy -i "$image" "$config" ::/EFI/BOOT/grub.cfg
xorriso -no_rc -as mkisofs -quiet -V WH_TEST -e efi.img -no-emul-boot -o "$directory/test.iso" "$directory/iso"
mv "$directory/test.iso" build/uefi-test.iso
