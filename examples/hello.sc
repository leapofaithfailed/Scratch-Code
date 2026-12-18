project "Hello Scratch"

var score = 0

sprite Player from "../assets/sprites/starter.svg" {
  when flag {
    set score to 0
    say "Use arrow keys to move!"
  }

  when key "right arrow" {
    move 10
    change score by 1
  }

  when message "celebrate" {
    if score > 4 {
      say "You win!"
    } else {
      think "Keep going!"
    }
  }
}
