bot "ScratchCode Example Bot"

prefix "!"

sprite Mascot from "../assets/sprites/bot_mascot.png" {
}

command "greet" aliases "hi" {
  reply "Hello {user}! You said: {args}"
  dm "Thanks for trying the ScratchCode example bot."
}

command "server" aliases "si, serverinfo" {
  embed {
    title "Server Info!"
    description "Details for {server}."
    color "#00008B"
    field "Server ID" "{server_id}" inline
    field "Members" "{member_count}" inline
    footer "Server Info"
    timestamp
  }
}

command "membercount" aliases "mc" {
  embed {
    title "Member Count"
    description "{server} has {member_count} members."
    color "#00008B"
    field "Members" "{member_count}" inline
    footer "Requested by {user}"
  }
}

command "help" {
  reply "Choose an option:"
  button "rules" label "Rules" style "primary"
  select "topic" {
    option "Rules" value "rules"
    option "Roles" value "roles"
  }
}

on button "rules" {
  reply "Please read the server rules."
}

on select "topic" {
  reply "You selected {selection}."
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
