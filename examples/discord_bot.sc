bot "ScratchCode Example Bot"

prefix "!"

sprite Mascot from "../assets/sprites/bot_mascot.png" {
}

command "greet" aliases "hi" {
  reply "Hello {user}! You said: {args}"
  dm "Thanks for trying the ScratchCode example bot."
}

on message "!hello" {
  reply "Hello from ScratchCode!"
  edit "This greeting was edited by the bot."
}

slash "ping" description "Replies with a mascot embed" {
  embed {
    title "Pong!"
    description "This embed was created from a .sc file."
    color "#5865F2"
    field "Status" "Online"
    image "Mascot"
  }
  reply_sprite "Mascot"
  edit "The mascot image was sent."
}
