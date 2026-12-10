# Texts to patients

One template per heading. {first}, {practice}, {phone}, {scheduling_link} and {portal_link} fill themselves;
anything else is passed as k=v. Minimum necessary: no diagnosis, no test, no reason for the referral.
Every text says who it is from and how to stop.

## welcome
Hi {first}, this is {practice}. Your doctor sent us a referral for you. Book a time that suits you here:
{scheduling_link} or call {phone}. Reply STOP to opt out.

## estimate
Hi {first}, it's {practice}. Before your visit on {date}: your estimated cost is ${amount}, from your
insurance benefits today. Questions? Call {phone}. Reply STOP to opt out.

## coverage-problem
Hi {first}, it's {practice}. We couldn't confirm your insurance for your visit on {date}. Please reply with a
photo of the front and back of your card, or call {phone}. Reply STOP to opt out.

## reminder
Hi {first}, a reminder from {practice}: your visit is {date} at {time}. Reply C to confirm or call {phone} to
reschedule. Reply STOP to opt out.
