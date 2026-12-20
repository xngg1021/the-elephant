package lab.dispatch

default permit := false

permit if {
    is_number(input.cents)
    is_number(input.cap)
    input.cents >= 0
    input.cents == floor(input.cents)
    input.cap == floor(input.cap)
    input.cents <= input.cap
}
