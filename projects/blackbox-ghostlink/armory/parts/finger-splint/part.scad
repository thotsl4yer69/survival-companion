// Finger splint: tube with the back third removed and ventilation slots.
finger_d = 19; length = 45;
$fn = 72;
wall = 1.8;
inner = finger_d + 2;            // room for padding
difference() {
  cylinder(h = length, d = inner + 2 * wall);
  translate([0, 0, -1]) cylinder(h = length + 2, d = inner);
  translate([-inner, inner * 0.18, -1]) cube([inner * 2, inner, length + 2]);      // open back
  for (z = [8 : 9 : length - 8]) translate([-inner, -inner * 0.15, z]) cube([inner * 2, 3, 4]);   // vents
}
