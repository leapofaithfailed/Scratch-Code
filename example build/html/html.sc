project "HTML Keyboard Demo"

sprite Explorer {
  when flag {
    go_to 0, 0
    say "Press the right arrow to move." for 2
  }

  when key "right arrow" {
    move 15
    say "Moved right!" for 1
  }

  when key "space" {
    say "Space pressed!" for 1
  }
}
