// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

/// @title FinNova Bank: a simple on-chain bank account
/// @notice Users deposit ETH, withdraw it, move it to other addresses inside
///         the bank and check their balance. Every operation is a transaction
///         (or a call) on the blockchain, so it is recorded on the local chain.
/// @dev Amounts are in wei (1 ETH = 10^18 wei). Solidity 0.8+ checks for
///      overflow and underflow on its own, so no SafeMath is needed.
contract FinNovaBank {
    string public constant BANK_NAME = "FinNova Bank";

    /// Balance of every customer, in wei.
    mapping(address => uint256) private balances;

    /// Sum of all customer balances. Always equals the ETH the contract holds.
    uint256 public totalDeposits;

    event Deposited(address indexed account, uint256 amount, uint256 newBalance);
    event Withdrawn(address indexed account, uint256 amount, uint256 newBalance);
    event Transferred(address indexed from, address indexed to, uint256 amount);

    /// @notice Deposit ETH into your FinNova account. Send the amount as the
    ///         transaction value (the VALUE field in Remix).
    function deposit() external payable {
        require(msg.value > 0, "Deposit must be more than 0");

        balances[msg.sender] += msg.value;
        totalDeposits += msg.value;

        emit Deposited(msg.sender, msg.value, balances[msg.sender]);
    }

    /// @notice Withdraw ETH from your FinNova account back to your wallet.
    /// @param amount Amount in wei.
    function withdraw(uint256 amount) external {
        require(amount > 0, "Amount must be more than 0");
        require(balances[msg.sender] >= amount, "Insufficient balance");

        // Checks-effects-interactions: update the balance before sending ETH,
        // so a malicious receiver cannot re-enter and withdraw twice.
        balances[msg.sender] -= amount;
        totalDeposits -= amount;
        emit Withdrawn(msg.sender, amount, balances[msg.sender]);

        (bool sent, ) = payable(msg.sender).call{value: amount}("");
        require(sent, "ETH transfer failed");
    }

    /// @notice Transfer funds from your FinNova account to another address.
    ///         The money stays in the bank; only the balances change.
    /// @param to     Address of the receiver.
    /// @param amount Amount in wei.
    function transfer(address to, uint256 amount) external {
        require(to != address(0), "Invalid receiver address");
        require(to != msg.sender, "Cannot transfer to yourself");
        require(amount > 0, "Amount must be more than 0");
        require(balances[msg.sender] >= amount, "Insufficient balance");

        balances[msg.sender] -= amount;
        balances[to] += amount;

        emit Transferred(msg.sender, to, amount);
    }

    /// @notice Your current balance, in wei.
    function checkBalance() external view returns (uint256) {
        return balances[msg.sender];
    }

    /// @notice Balance of any account, in wei. Useful to verify the receiver
    ///         of a transfer without switching accounts.
    function balanceOf(address account) external view returns (uint256) {
        return balances[account];
    }

    /// @notice ETH actually held by the contract. Should equal totalDeposits.
    function contractBalance() external view returns (uint256) {
        return address(this).balance;
    }

    // No receive() or fallback(): plain ETH sent to the contract without
    // calling deposit() is rejected, so no money ends up without an owner.
}
