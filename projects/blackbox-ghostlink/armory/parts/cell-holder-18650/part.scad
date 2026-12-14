// Cylindrical cell holder: half-embedded cradles, end walls with contact slots.
cells = 4; cell_d = 18.6; cell_l = 65.5;
$fn = 72;
wall = 2.4; gap = 1.2; floor_t = 2;
pitch = cell_d + gap;
box_x = cell_l + 2 * wall + 1;
box_y = cells * pitch + wall * 2 - gap;
box_z = floor_t + cell_d * 0.55;
difference() {
  cube([box_x, box_y, box_z]);
  for (i = [0 : cells - 1]) {
    y = wall + cell_d / 2 + i * pitch;
    translate([wall, y, floor_t + cell_d / 2]) rotate([0, 90, 0]) cylinder(h = cell_l + 1, d = cell_d + 0.4);
    for (x = [-1, box_x - wall - 1]) translate([x, y - 3, floor_t + 2]) cube([wall + 2, 6, box_z]);   // contact slots
  }
  translate([box_x / 2 - 10, -1, floor_t + 2]) cube([20, wall + 2, box_z]);                            // wire exit
}
