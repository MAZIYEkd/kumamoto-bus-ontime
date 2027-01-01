variable "region" {
  description = "AWS region. The bootstrap stack has to be in the same one."
  type        = string
  default     = "ap-northeast-1"
}

variable "alert_email" {
  description = "Where alarms and budget alerts go. Empty: no mail, and no budget."
  type        = string
  default     = ""
  sensitive   = true

  validation {
    condition     = var.alert_email == "" || can(regex("^[^@\\s]+@[^@\\s]+$", var.alert_email))
    error_message = "alert_email must be an e-mail address."
  }
}

variable "monthly_budget_usd" {
  description = "AWS Budgets sends a mail at 80% of this, and when the forecast passes it."
  type        = number
  default     = 5
}

variable "polls_per_run" {
  description = <<-EOT
    Polls per minute, 1 or 2. Two polls 30 s apart find about half as many early buses again,
    but the function then waits 30 s of every minute, which costs about 4 USD a month outside
    the free tier. The data's terms of use allow no more than 2.
  EOT
  type        = number
  default     = 1

  validation {
    condition     = contains([1, 2], var.polls_per_run)
    error_message = "polls_per_run must be 1 or 2."
  }
}

variable "reserved_concurrency" {
  description = <<-EOT
    Upper limit of parallel runs for the API function. -1 is off. New AWS accounts have 10
    parallel runs in total and refuse any reservation, so it can only be set (to 5, say)
    after a quota increase.
  EOT
  type        = number
  default     = -1
}

variable "raw_days" {
  description = "Days to keep the one-minute raw files. The hourly archive holds the same bytes."
  type        = number
  default     = 14
}

variable "log_days" {
  description = "Days to keep the functions' logs."
  type        = number
  default     = 14
}
