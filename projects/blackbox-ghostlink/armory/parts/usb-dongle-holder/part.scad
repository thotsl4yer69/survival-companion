// Dongle sleeve (open both ends) with a V-groove saddle and two cable-tie tunnels. Printed standing up.
dongle_w = 25.5; dongle_h = 13.5; length = 50; pole_d = 25;
$fn = 48;
wall = 2.4; cl = 0.4;
ow = dongle_w + cl + 2 * wall; oh = dongle_h + cl + 2 * wall;
sb = max(pole_d * 0.35, 9);
depth = min(pole_d * 0.3, sb - 4.5);
a = min(pole_d * 0.45, ow / 2 - 1);
difference() {
  union() {
    translate([-ow / 2, 0, 0]) cube([ow, oh, length]);
    translate([-ow / 2, -sb + 0.01, 0]) cube([ow, sb, length]);
  }
  translate([-(dongle_w + cl) / 2, wall, -1]) cube([dongle_w + cl, dongle_h + cl, length + 2]);
  translate([0, -sb, -1]) linear_extrude(length + 2) polygon([[-a, -1], [a, -1], [a, 0], [0, depth], [-a, 0]]);
  for (z = [length * 0.2, length * 0.8 - 4]) translate([-ow / 2 - 1, -sb + depth + 1.2, z]) cube([ow + 2, 2.2, 4]);
  for (z = [8 : 8 : length - 8]) translate([-dongle_w * 0.3, oh - wall - 1, z]) cube([dongle_w * 0.6, wall + 2, 2.5]);
}
